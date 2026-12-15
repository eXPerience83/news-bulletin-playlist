"""Small server-rendered scheduler setting and status summary."""

from __future__ import annotations

import html

from news_bulletin_playlist.scheduler_interval import (
    MAX_INTERVAL_SECONDS,
    MIN_INTERVAL_SECONDS,
    SchedulerIntervalSetting,
)
from news_bulletin_playlist.web_locale import tr, tr_html


def scheduler_interval_summary(setting: SchedulerIntervalSetting) -> str:
    sources = {
        "saved": "Saved setting",
        "environment": "Deployment environment",
        "default": "Built-in default",
        "override": "Runtime override",
    }
    return tr_html(
        "Scheduler interval: {seconds} seconds · {source}",
        seconds=setting.seconds,
        source=tr(sources[setting.source]),
    )


def render_scheduler_controls(
    setting: SchedulerIntervalSetting | None, *, csrf_token: str, inspection_hold: bool
) -> str:
    if setting is None:
        return ""
    form = (
        ""
        if inspection_hold
        else f"""
<form method="post" action="/admin/scheduler/interval" class="filter-form">
  <input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">
  <label>{tr_html("Interval (seconds)")}
    <input type="number" name="interval_seconds" min="{MIN_INTERVAL_SECONDS}"
           max="{MAX_INTERVAL_SECONDS}" step="1" value="{setting.seconds}" required>
  </label>
  <button class="button" type="submit">{tr_html("Save scheduler interval")}</button>
</form>
<p class="muted">
  {tr_html("Changing the interval re-arms the wait without starting a Spotify cycle.")}
</p>
"""
    )
    return f"""
<section class="section card admin-panel" aria-labelledby="scheduler-interval-heading">
  <h2 id="scheduler-interval-heading">{tr_html("Scheduler interval")}</h2>
  <p>{scheduler_interval_summary(setting)}</p>
  {form}
</section>
"""
