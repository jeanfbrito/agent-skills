# A photo that cannot be taken again (catalog, web)

Use a profile view, not a 3/4 view. Then:

1. **Mask.** A catalog cut-out (`.webp`, `.png`) has an alpha channel. Use it
   as the outline. Brightness fails there: transparent pixels read as black.
2. **Test for perspective, then level.** A tilt gives every edge that is
   parallel to the object's axis the same slope. Perspective gives them
   different slopes, and it changes the spacing of a repeated feature along
   the object. Compare the slopes of two such edges at different heights, and
   the spacing of a repeated feature at the two ends of one stretch. Same values: remove the
   slope, then measure. Different values: use a perspective map along the
   axis. On a 920 mm rifle the top rail sloped 0.0137 px/px and the bottom
   rail 0.003 px/px. A model levelled by 0.783° had stations near the middle
   about 38 mm off.
3. **Two anchors.** Take one scale from a published length of the object.
   Take a second scale from a feature whose size a standard fixes, for example
   Picatinny slot centers at 10.01 mm (MIL-STD-1913). Fit many repeats, not two.
   A steady difference between the two scales has a cause: perspective, a
   wrong end point, or a different product. Find the cause before you report
   the difference as an error. On the rifle, the rail gave 903 mm against the
   published 920 mm with one scale, and 923 mm with a perspective map.
4. **Cross-check views.** A round part has one diameter. Measure it in two
   views that you scaled separately. They must agree.
5. **Check every stretch.** Read the standard feature on each stretch where
   it shows, through your final map. One stretch that agrees is not proof.
   First make sure that each stretch is the standard feature. On the rifle,
   two rails had covers. Their ribs were 1 mm deep, not 3 mm, with a different
   pitch, and they gave a wrong perspective map.
   An outline match between your model and the photo does not test the scale,
   because the two use the same map.

Report each value as estimated, with that error. A standard feature gives a
scale only in its own plane, the same as a ruler (section 2).
