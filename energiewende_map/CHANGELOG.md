# Changelog

## 0.3.3
- The sidebar entry is now visible to all Home Assistant users, not only admins (`panel_admin: false`)

## 0.3.2
- Plant dots of little-used energy sources now nearly disappear: visibility scales with the current utilisation of installed capacity (about 55 % = full brightness) and changes smoothly when new data arrives

## 0.3.1
- Fix flickering map: plant glints now fade in and out softly over about 2 s instead of flashing for a single frame; at most 6 at a time and none with reduced motion enabled

## 0.3.0
- Zoom and pan the map: mouse wheel, drag, double click, pinch on touch screens and +/−/reset buttons
- Screenshot button: exports the current view incl. panels and timestamp as PNG (download, or share on mobile)
- Documentation: AI development disclaimer, configuration, troubleshooting and project structure

## 0.2.2
- Fix a bright box building up behind the wind layer: trails are now drawn per particle and the layer is cleared every frame

## 0.2.1
- Detect Overpass overload responses (HTML pages, HTTP 429/504, JSON with a runtime error remark) instead of treating them as empty results
- Retry failed plant categories every hour instead of waiting 30 days; empty categories from older versions are retried too
- Use more Overpass mirrors and back off between attempts
- The map reloads plant locations as soon as new ones are available

## 0.2.0
- Add a custom AppArmor profile, raising the security rating to 8
- Wind particles fade out softly around Germany; no visible edge of the wind field or the base map any more
- Cross-border flows move slowly at a constant speed; the amount is shown by the line thickness

## 0.1.0
- First release: live map with generation mix, cross-border flows, day-ahead prices, grid frequency, wind flow and power plant locations
- Optional Home Assistant sensors (`sensor.energiewende_*`)
