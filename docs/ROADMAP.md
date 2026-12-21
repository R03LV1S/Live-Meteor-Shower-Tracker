# Roadmap

Planned features for astronomy users, grouped by effort. Status: **planned** unless noted.

## Tier 1 — quick wins

1. **Event filters + saved views** *(done)* — filter history by confidence, status, grid cell; sort by time or confidence; remember the last view.
2. **IMO-style report + CSV export** *(done)* — per-night CSV and an International Meteor Organization-style summary.
3. **Session manifest** *(done)* — store app version, MetDetPy commit, provider, mask hash, detection settings and active shower per run.
4. **Meteor shower calendar + auto-tagging** *(done)* — active shower shown on the dashboard and stored with each run.
5. **Moon / twilight / darkness panel** *(done)* — observer location, moon phase and rise/set, sunset/sunrise, astronomical darkness; optional auto-pause outside darkness.
6. **Nightly summary report** *(done)* — counts per hour, confidence histogram, hot cells and best events as Markdown.
7. **Audio / spoken alerts** *(done)* — beep or speak the count on detection, with volume.

## Tier 2 — astronomy upgrades

8. **Physics-based false-positive filter** *(done)* — angular speed, linearity, duration and direction consistency to classify planes, satellites, birds and noise.
9. **Magnitude and angular-length estimation** *(done: length/speed/relative magnitude; absolute photometry needs calibration)* — per-event length, speed and relative magnitude, included in exports.
10. **Sky-quality / cloud monitor** *(done)* — background brightness, star count, SQM-like value, cloud/dawn detection and auto-pause.
11. **FITS capture around events** *(done)* — raw frames before/after each detection with metadata.
12. **FOV / pointing calibration wizard** *(done)* — sensor size, focal length, rotation and centre coordinates to derive field of view and plate scale.
13. **True frame stabilization** *(done)* — align frames to a reference with star matching (ECC/ORB); keep Motion guard as the fallback for shakes.
14. **ZHR estimator** *(done)* — observed rate and Zenithal Hourly Rate with error bars from FOV, limiting magnitude and radiant altitude.
15. **GMN / camera-network export** *(done: GMN-style bundle)* — FITS plus FTPdetectinfo-style output for Global Meteor Network compatibility.

## Tier 3 — big bets

16. **Multi-camera triangulation** *(done)* — synchronized cameras give trajectory, altitude and orbit.
17. **Secure remote access** *(done)* — token auth, optional TLS, read-only viewer vs control roles. Passkeys are a future add-on.
18. **Multi-source capture** *(done)* — several cameras at once with per-source counters and a merged map.
19. **Season-long analytics database** *(done)* — SQLite/DuckDB over months of runs for shower comparisons and rate curves.
