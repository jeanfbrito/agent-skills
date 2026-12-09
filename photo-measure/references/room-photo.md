# Room photo: furniture and device positions (no card)

Use this when the goal is where things stand in a room (a floor plan, a 3D
house model), not millimetre sizes. Expected error: ±0.05–0.2 m on the floor,
±0.2–0.35 m where no wall corner shows.

## References

The building is the reference. You do not need a card.

- Room interior widths from the plan: the wall corners at floor level are
  known floor points.
- Doors: 0.80 x 2.10 m (check the plan). Window widths and sills from the plan.
- The floor-tile grid: count tiles against a known wall length to get the tile
  size, then use tile corners as many floor points.
- Check a reference object's model from the photo (a logo, a label) or from
  the user before you use its published size. A smart-plug name ("K1 Max")
  named the wrong printer. The real ones were a Flashforge AD5X and an Ender 7.

## Plan heights are unknowns

Fit the ceiling height and other plan heights. Do not trust them. A plan said
2.70 m. Four rooms, measured separately, gave 2.85–2.91 m. A wall map built on
2.70 m had a leave-one-out error of 242 mm. An error that large on known
geometry shows that a reference is wrong.

## When plane maps disagree, fit a camera

Fit one camera model (focal length, pose, tile grid) to the floor tiles, the
wall lines and the ceiling lines together. Leave the image centre free: phone
photos are often cropped (one settled 21 px off centre). The camera then maps
any pixel to any plane: the floor, a wall, or a table top at a known height.
Triangulate an item that 2 photos show. Report the gap between the 2 rays.

## Cross-checks

- Rooms with the same floor must give the same tile size. A room that differs
  (0.515 m against 0.44–0.46 m) has a wrong scale.
- A published size of a visible device (an access point, a TV's 16:9 shape)
  checks the scale on its plane.
- Draw every final box back onto the photo and look at it.

## Report

Per item: measured or estimated, the error in metres, and how. Name the hidden
items, and the item ends that you assumed (against a wall, a typical depth).
