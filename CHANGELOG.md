# Changelog

## 0.3.4

- The description shows the settings page as it looks in OrcaSlicer's standard Configure window (preview on top, settings below). The plugin itself is unchanged.

## 0.3.3

- The settings page fits the window OrcaSlicer gives it (the process preset's Configure window is small): the settings scroll in their own column next to a preview that shrinks to fit, and in a narrow window the preview sits above them at a fixed height. A button hides the preview to give the settings the whole window.
- The file button is drawn by the plugin and follows the plugin's language (the system button followed the OS language).
- The description shows the settings page.

## 0.3.2

- OrcaSlicer's language is now taken only from orca.host.app_info(), asked when the settings page opens and on application events such as a slice starting. The plugin no longer reads OrcaSlicer's config file, which also holds sign-in tokens (flagged by Orca Cloud's automated check).

## 0.3.1

- Licensed under the Apache License 2.0: license text, copyright and SPDX header in the plugin.
- The description links to the source on GitHub.
- Published from GitHub releases.

## 0.3.0

- English and Japanese: the settings page and the slicing messages follow OrcaSlicer's language, or the language picked on the settings page.
- Ready for Orca Cloud: plugin file `svg_ring_infill_any.py`, icon, description and a GitHub release workflow.

## 0.2.0

- Per-object settings, matched by object name: own SVG, center, rotation, spacing and more.
- At 100 % infill density the rings are packed with no gaps.
- Ring spacing 0 (the default) takes the spacing from the infill density.
- SVG by file path; drag and drop is not offered (OrcaSlicer's settings page does not accept dropped files).

## 0.1.0

- First version: rings around the lines of an SVG, with a movable, rotatable center and a live preview.
