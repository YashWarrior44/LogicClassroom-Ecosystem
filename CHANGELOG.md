# Changelog

## LogicBoard 3.2.0

### LogicBoard

**PDF and PowerPoint**
- PDFs are now **drawn from the PDF itself**, not turned into pictures first.
  Pages are sharp at any size, a 1000-page book imports in a moment, and it
  adds only its own size to the board. Drawing happens in a separate process,
  so a heavy page cannot freeze the board.
- PowerPoint decks work the same way, from one PDF made by PowerPoint.
- Boards saved before this open and look as they did. A board with a PDF or
  a deck added by this version **needs this version or later**: an older one
  shows those pages blank.
- Importing PowerPoint with its animations is gone. Every slide comes in
  complete.
- Landscape documents are fitted to the page; portrait ones fill its width.
- **Open with LogicBoard** can add to the board that is already open, saved
  or not, and has layout controls.
- The Media Manager shows tall pages and photos whole, in cards their shape.
- The slides of a placed deck can be turned again after its board is reopened.

**Pages**
- The scrolling page list no longer redraws its pages to scroll, so it is
  much smoother, above all on a 4K board.
- The page list opens with one whole page fitted to the screen, clear of the
  toolbar, and stays fitted until somebody zooms it.
- Prev, Next and the pages panel glide to the start of the page.
- A **scroll handle** on the right edge replaces the thin scroll bar: one
  size however long the board, always there when there is something to
  scroll. Drag it to go anywhere, or tap an arrow to move a screen. A
  finger on it scrolls and never writes.
- Page cards take the shape of their page.
- Cards no longer vanish when pages are flicked, dragged or deleted quickly.

**Writing and erasing**
- Dual Pen's back tip can be **Scroll**, in the scrolling page list: write
  with the pen, scroll with a finger.
- The lasso and selection lines are clean, thick and sharp, with no tint.
- The **highlighter** is now a thick pen you can see through: the same width
  whichever way it goes, with round ends. Older highlights look as they did.
- **Erasing is exact.** What is rubbed out stays out and nothing beside it
  goes. Thick pens, highlighters and brushes used to be rebuilt when the
  eraser lifted, which brought some of the ink back and lost some elsewhere.
- The eraser reaches all of a brush stroke, and the object eraser no longer
  takes one it only came near.
- Palm calibration works on boards that report a hand as a pen's eraser.

**Look**
- The Drawing Tool and Eraser panels are tidied: everything on one set of
  edges, icons and names centred, six back tips in two readable rows, and a
  brush that looks like a brush.
- Square eraser tiles, a slightly smaller toolbar, and 3D shape names that
  fit their tiles.
- The toolbar stays on the screen when the page count grows, and the shape
  button shows the whole name of its shape.

## LogicBoard 3.1.4 · LogicShare 1.1.3

The whole ecosystem is now free and open source under the GPL-3.0, and all
three apps update from this repository's Releases (`LogicBoard-v*` and
`LogicShare-v*` tags).

These versions are also published once in the apps' old repositories
(`LogicBoard`, `LogicShare-Windows`, `LogicShare_Android`), so copies
installed before the move pick them up and follow this repository from
then on.

### LogicBoard

**Writing and erasing**
- New **Lasso eraser**: draw a loop around what should go and everything
  inside it is erased in one step — one undo brings it all back.
- The **Drawing Tool** and **Eraser** panels are redesigned: the tools are
  stacked on the left, everything about the chosen tool on the right, and
  the two columns end level.
- The eraser preview shows the eraser at its **true size**, all the way to
  200 px; it used to stop growing halfway along the slider.
- The pen slider gives its **first third to 1–10 px**, the sizes used most,
  so they are easy to set exactly; the rest of the slider covers 11–40 px.
- The highlighter goes up to **60 px**, and its preview shows it whole.
- The brush nib sits at **45°**, and the brush can be the Dual Pen's back tip.
- A new palette of 23 distinct shades plus a custom colour, shared by the
  pen and shape tools; the default ink is a lighter blue.
- Shapes have their own colour column.
- Settings has a **palm size** control for palm rejection.

**Pages**
- Deleting a page no longer scrambles the pages panel. A tapped delete
  button used to fling the list several cards down and leave pages missing
  or showing under the wrong number.
- The pages below a deleted one slide up into its place.
- **Drag to reorder** is animated end to end — the page lifts, a dashed slot
  shows where it will land, and it settles into place — and runs well within
  a 60 fps frame (shadows are drawn from a cache, and page previews wait
  until nothing is moving).
- The page counter is a single number tile between Prev and Next. It sizes
  itself to the board's page count and never clips a large number.

**Media**
- "Remove From Board" is yellow, set apart from the red "Delete Media".
- Media that has not been rendered gets a **Render** button.
- When PowerPoint is not installed, LogicBoard says so instead of reporting
  a failed import.
- The Media Manager remembers the chosen Layout until it is changed or
  LogicBoard restarts.

**Everywhere**
- Scrollbars are solid, wider and round-ended, so they can be seen and
  grabbed on a board.
- A closed panel (Settings, the tool panels, Pages, Files, Media Manager)
  is now freed instead of staying alive hidden until LogicBoard quits —
  opening and closing them over a lesson no longer piles up memory.
- The toolbar is 15 % smaller.
- A new logo and pen icon.
- A smaller install: unused Qt libraries and the FFmpeg multimedia stack are
  no longer shipped; the click sound is played by Windows itself.
- Update checks get through school proxies (PAC scripts, certificate
  revocation servers that are blocked) and explain what went wrong when they
  cannot.

### LogicShare (Windows)
- Warns when Windows Firewall is keeping it from seeing the boards, with a
  button that asks Windows for access again.
- A smaller install, as for LogicBoard.

### LogicShare (Android)
- Finds its updates in this repository's `LogicShare-v*` releases.

## Earlier releases

Releases before the move to open source were not recorded in a changelog.
[`LogicBoard/CHANGES.md`](LogicBoard/CHANGES.md) keeps the engineering notes
from the LogicBoard v3 redesign.
