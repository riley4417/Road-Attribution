# Road Centerline Attribution Tool

## Project Overview
A Python desktop GIS tool for automatically attributing road centerline shapefiles from address point data. Built with tkinter (GUI), GeoPandas (spatial processing), Matplotlib (embedded map), and the Anthropic API (AI analyst chatbot).

## File Structure
```
road_attribution/
  main.py               — Main GUI application (tkinter)
  attribution_engine.py — Core spatial attribution logic (pure function)
  chatbot.py            — Claude API integration (AI analyst panel)
  requirements.txt      — Python dependencies
  CLAUDE.md             — This file
```

## Tech Stack
- **Python** (3.10+)
- **tkinter / ttk** — desktop GUI
- **GeoPandas / Shapely** — shapefile I/O and spatial operations
- **Matplotlib** (embedded via FigureCanvasTkAgg) — map view
- **Anthropic Python SDK** (`anthropic`) — Claude Opus 4.6 chatbot
- **Pandas / NumPy** — data handling

## Running the App
```bash
pip install -r requirements.txt
# Set your API key for the AI analyst (required for chat panel only)
set ANTHROPIC_API_KEY=sk-ant-...
python main.py
```

## How Attribution Works
1. User loads a road centerlines shapefile and an address points shapefile
2. User configures field mapping: which column = street name, which = house number
3. Each road segment is buffered by a user-defined distance
4. Address points within the buffer are found via spatial index
5. **ROAD_NAME** — mode of street name among nearby address points
6. **FROM_L / TO_L** — min/max house number on the left side of the directed line
7. **FROM_R / TO_R** — min/max house number on the right side of the directed line
8. **SPEED_LIM** — keyword match against a road-type field using user-defined rules
9. Left/right is determined by cross product of the nearest segment direction vector and the point offset

## Key Classes

### `attribution_engine.py`
- `attribute_centerlines(centerlines_gdf, address_gdf, ...)` — pure function, returns attributed GeoDataFrame
- `_determine_side(line, point)` — returns 'L' or 'R' using cross product geometry

### `main.py`
- `App(tk.Tk)` — main window, owns all state
- `FieldMappingDialog` — maps address point columns to name/number fields
- `SpeedRulesDialog` — keyword → speed limit rules, picks road-type field
- `EditPanel` — inline editor for a selected road segment's attributes
- `ChatPanel` — AI analyst UI (streaming chat, quick-action buttons)

### `chatbot.py`
- `AttributeAnalyst` — wraps Anthropic SDK, manages conversation history
- Data is injected into the system prompt with ephemeral prompt caching
- Conversation resets whenever `set_data()` is called (i.e. after each attribution run)
- Runs API calls on a daemon thread; callers use `widget.after()` to update UI

## Output Columns Added to Shapefile
| Column | Type | Description |
|---|---|---|
| ROAD_NAME | str | Street name |
| FROM_L | int | Lowest house number, left side |
| TO_L | int | Highest house number, left side |
| FROM_R | int | Lowest house number, right side |
| TO_R | int | Highest house number, right side |
| SPEED_LIM | int | Speed limit (mph) |

## UI Layout
```
[ Toolbar: Load Roads | Load Addr Pts | Config Fields | Config Speed | Run | Save ]
+─────────────────────────────────┬──────────────────────────────────────+
│                                 │  Attributed Segments (table)         │
│         Map View                │  sortable, click to select segment   │
│    (matplotlib, zoomable)       ├──────────────────────────────────────┤
│                                 │  Edit Selected Segment (form)        │
│  gray = unattributed            ├──────────────────────────────────────┤
│  blue = attributed              │  AI Analyst (Claude Opus)            │
│  yellow = selected              │  [Summarize] [Find Empty] [Dupes]    │
│                                 │  chat input + streaming responses    │
+─────────────────────────────────┴──────────────────────────────────────+
[ Status bar ]
```

## Potential Improvements / Ideas
- Export to CSV in addition to shapefile
- Support GeoJSON input/output
- Add a progress bar during attribution (currently status bar text only)
- Add address range validation (FROM should be less than TO)
- Support loading a separate speed limit reference shapefile
- Add undo/redo for manual edits
- Highlight segments on map when selected from chat response
- Filter/search the attribute table
- Support batch-editing multiple selected segments
