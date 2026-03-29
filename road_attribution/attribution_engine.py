"""
attribution_engine.py
Core spatial logic for auto-attributing road centerlines from address point data.
"""

import geopandas as gpd
import pandas as pd
import numpy as np


def _determine_side(line, point):
    """
    Returns 'L' or 'R' depending on which side of a directed LineString the point falls.
    Uses the cross product of the nearest segment's direction vector and the point offset.
    """
    coords = list(line.coords)
    if len(coords) < 2:
        return None

    pt = np.array([point.x, point.y])
    min_dist = float('inf')
    best_cross = 0.0

    for i in range(len(coords) - 1):
        a = np.array(coords[i])
        b = np.array(coords[i + 1])
        ab = b - a
        ab_len_sq = np.dot(ab, ab)
        if ab_len_sq == 0:
            continue
        t = np.clip(np.dot(pt - a, ab) / ab_len_sq, 0.0, 1.0)
        proj = a + t * ab
        dist = np.linalg.norm(pt - proj)
        if dist < min_dist:
            min_dist = dist
            # cross product: positive = left of direction, negative = right
            best_cross = ab[0] * (pt[1] - a[1]) - ab[1] * (pt[0] - a[0])

    return 'L' if best_cross > 0 else 'R'


def attribute_centerlines(
    centerlines_gdf,
    address_gdf,
    name_field,
    number_field,
    buffer_dist=50,
    speed_rules=None,
    road_type_field=None,
    progress_callback=None,
):
    """
    Auto-attribute road centerlines from address point source data.

    Parameters
    ----------
    centerlines_gdf : GeoDataFrame
        Road centerline features (any projected CRS).
    address_gdf : GeoDataFrame
        Address point features with street name and house number fields.
    name_field : str
        Column in address_gdf containing the street/road name.
    number_field : str
        Column in address_gdf containing the house/address number.
    buffer_dist : float
        Search radius around each segment (in CRS units — feet or meters).
    speed_rules : dict or None
        Mapping of road-type keyword (str) -> speed limit (int).
        Keywords are matched case-insensitively against the road_type_field value.
    road_type_field : str or None
        Column in centerlines_gdf used to look up speed limit rules.
    progress_callback : callable(current, total) or None
        Optional progress reporter.

    Returns
    -------
    GeoDataFrame
        Copy of centerlines_gdf with added/updated columns:
        ROAD_NAME, FROM_L, TO_L, FROM_R, TO_R, SPEED_LIM
    """
    result = centerlines_gdf.copy()

    # Reproject address points to match centerlines CRS
    if centerlines_gdf.crs is not None and address_gdf.crs is not None:
        if centerlines_gdf.crs != address_gdf.crs:
            address_gdf = address_gdf.to_crs(centerlines_gdf.crs)

    # Ensure output columns exist
    for col in ['ROAD_NAME', 'FROM_L', 'TO_L', 'FROM_R', 'TO_R', 'SPEED_LIM']:
        if col not in result.columns:
            result[col] = pd.NA

    # Build spatial index once
    addr_sindex = address_gdf.sindex
    total = len(result)

    for i, (idx, road) in enumerate(result.iterrows()):
        if progress_callback:
            progress_callback(i, total)

        geom = road.geometry
        if geom is None or geom.is_empty:
            continue

        # --- Find nearby address points via spatial index ---
        buf = geom.buffer(buffer_dist)
        candidate_idxs = list(addr_sindex.intersection(buf.bounds))
        if not candidate_idxs:
            continue

        nearby = address_gdf.iloc[candidate_idxs].copy()
        nearby = nearby[nearby.intersects(buf)]
        if nearby.empty:
            continue

        # --- Road Name: mode of street name among nearby points ---
        names = nearby[name_field].dropna().astype(str)
        names = names[names.str.strip() != '']
        if not names.empty:
            result.at[idx, 'ROAD_NAME'] = names.mode().iloc[0].strip()

        # --- Address Ranges: split by L/R side, take min/max ---
        try:
            nearby = nearby.copy()
            nearby['_num'] = pd.to_numeric(nearby[number_field], errors='coerce')
            nearby = nearby.dropna(subset=['_num'])

            left_nums, right_nums = [], []
            for _, addr_row in nearby.iterrows():
                side = _determine_side(geom, addr_row.geometry)
                if side == 'L':
                    left_nums.append(addr_row['_num'])
                elif side == 'R':
                    right_nums.append(addr_row['_num'])

            if left_nums:
                result.at[idx, 'FROM_L'] = int(min(left_nums))
                result.at[idx, 'TO_L'] = int(max(left_nums))
            if right_nums:
                result.at[idx, 'FROM_R'] = int(min(right_nums))
                result.at[idx, 'TO_R'] = int(max(right_nums))
        except Exception:
            pass

        # --- Speed Limit: keyword match against road type field ---
        if speed_rules and road_type_field and road_type_field in road.index:
            road_type_val = str(road[road_type_field]).upper()
            for keyword, speed in speed_rules.items():
                if keyword.upper() in road_type_val:
                    result.at[idx, 'SPEED_LIM'] = speed
                    break

    if progress_callback:
        progress_callback(total, total)

    return result
