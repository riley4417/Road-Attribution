"""
chatbot.py
Claude-powered analyst for road attribute data.
Uses streaming + prompt caching so repeated questions about the same dataset are fast.
"""

import threading
import pandas as pd
import anthropic

SYSTEM_PROMPT = """\
You are a GIS data analyst assistant embedded in a Road Centerline Attribution Tool.
Your job is to help users understand and improve their road attribute data quality.

The attribute table has these columns:
  ID        — segment identifier
  ROAD_NAME — street name
  FROM_L    — lowest house number on the LEFT side of the road
  TO_L      — highest house number on the LEFT side
  FROM_R    — lowest house number on the RIGHT side
  TO_R      — highest house number on the RIGHT side
  SPEED_LIM — posted speed limit (mph)

When responding:
- Give counts and percentages (e.g. "42 of 100 segments (42%) are missing ROAD_NAME")
- For empty-field queries: list segment IDs grouped by which field(s) are empty
- For duplicate queries: group by value and list IDs under each group
- Keep answers concise and actionable
- Use bullet points and short headers where helpful
"""

_MAX_FULL_ROWS = 300   # show full CSV below this; truncate + stats above


def _build_data_context(gdf) -> tuple[str, int]:
    """Return (csv_string, total_row_count) for the current GeoDataFrame."""
    cols = ["ROAD_NAME", "FROM_L", "TO_L", "FROM_R", "TO_R", "SPEED_LIM"]
    records = []
    for idx, row in gdf.iterrows():
        d = {"ID": idx}
        for c in cols:
            v = row.get(c, "")
            d[c] = "" if (v is None or (isinstance(v, float) and pd.isna(v))) else str(v)
        records.append(d)

    df = pd.DataFrame(records)
    total = len(df)

    if total <= _MAX_FULL_ROWS:
        return df.to_csv(index=False), total

    # Truncated: show head + tail + a note
    sample = pd.concat([df.head(50), df.tail(50)])
    csv_str = (
        f"[Note: {total} total segments — showing first 50 and last 50 rows only]\n\n"
        + sample.to_csv(index=False)
    )
    return csv_str, total


class AttributeAnalyst:
    """
    Wraps Claude API for multi-turn conversation about the attribute table.

    The attributed GeoDataFrame is injected into the system prompt and cached
    (ephemeral prompt caching) so repeated questions hit the cache.
    Conversation history resets whenever set_data() is called.
    """

    def __init__(self):
        self._client: anthropic.Anthropic | None = None
        self._history: list[dict] = []
        self._data_csv: str | None = None
        self._total_rows: int = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_data(self, gdf):
        """Call this whenever the attributed GeoDataFrame changes."""
        self._history = []
        if gdf is None or gdf.empty:
            self._data_csv = None
            self._total_rows = 0
            return
        csv_str, total = _build_data_context(gdf)
        self._data_csv = csv_str
        self._total_rows = total

    def clear_history(self):
        self._history = []

    def ask(
        self,
        question: str,
        on_token=None,
        on_done=None,
        on_error=None,
    ):
        """
        Send a question to Claude (non-blocking, runs on a daemon thread).

        Callbacks are called from that thread — callers must marshal to the
        main thread (e.g. tkinter's widget.after()) if updating the UI.
        """
        if not self._data_csv:
            if on_error:
                on_error("No data available. Load shapefiles and run attribution first.")
            return

        self._history.append({"role": "user", "content": question})

        # Build system prompt — data block gets a cache breakpoint so
        # subsequent questions about the same dataset are cheap.
        system = [
            {
                "type": "text",
                "text": SYSTEM_PROMPT,
            },
            {
                "type": "text",
                "text": (
                    f"Current attribute table "
                    f"({self._total_rows} total road segments):\n\n"
                    f"{self._data_csv}"
                ),
                "cache_control": {"type": "ephemeral"},
            },
        ]

        threading.Thread(
            target=self._worker,
            args=(system, list(self._history), on_token, on_done, on_error),
            daemon=True,
        ).start()

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _get_client(self) -> anthropic.Anthropic:
        if self._client is None:
            self._client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
        return self._client

    def _worker(self, system, messages, on_token, on_done, on_error):
        try:
            client = self._get_client()
            full_response = ""

            with client.messages.stream(
                model="claude-opus-4-6",
                max_tokens=2048,
                system=system,
                messages=messages,
            ) as stream:
                for text in stream.text_stream:
                    full_response += text
                    if on_token:
                        on_token(text)

            # Append assistant turn to shared history
            self._history.append({"role": "assistant", "content": full_response})

            if on_done:
                on_done()

        except anthropic.AuthenticationError:
            self._history.pop()  # remove the failed user turn
            if on_error:
                on_error(
                    "Authentication failed.\n"
                    "Set the ANTHROPIC_API_KEY environment variable and restart the app.\n"
                    "  Windows: set ANTHROPIC_API_KEY=sk-ant-...\n"
                    "  PowerShell: $env:ANTHROPIC_API_KEY='sk-ant-...'"
                )
        except anthropic.APIConnectionError:
            self._history.pop()
            if on_error:
                on_error("Network error — check your internet connection and try again.")
        except Exception as exc:
            self._history.pop()
            if on_error:
                on_error(str(exc))
