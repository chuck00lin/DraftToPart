# Reference values for printed parts and real objects

Read this when you need a size the person has not given you. Every value here is
a starting point, not a measurement: when you use one, say so in the node note
("M3 clearance hole 3.4 mm (ISO 273 medium)"). Printers differ, so anything that
must fit something else needs a small test print before the real one.

The printing values below are for FDM (filament) printers. Do not assume the
person uses one: ask how the part will be made. For a resin printer, a powder
printer or a printing service, ask for that printer's or service's design
guidelines instead. How to orient and split the parts for printing is the
person's choice.

## Measuring the person's real objects

A wrong size for the phone, the shelf or the screw is the most common reason a
first print fails. In order of preference:

1. **Ask them to measure** with a ruler or calipers. Say which sizes matter and
   where to measure (for example "thickness with the case on, at the thickest
   point near the camera").
2. **A photo with a known object beside it**, when they cannot measure. Ask for:
   - the camera held straight above (or straight in front), not at an angle,
     from about half a metre away and zoomed in, so perspective distorts less;
   - a reference object lying flat next to the object, in the same plane: a
     bank or ID card is best (see the table below);
   - a second photo from the side for thicknesses.

   They can save the photos in the project folder or paste them to you. Measure
   in pixels along the reference and along the object, convert, and give the
   uncertainty (a few percent at best; more for anything not in the reference's
   plane). Round to sensible values.
3. **A standard part** on the object (a screw head, a USB-C plug, a battery)
   whose size is known.
4. **Ask for one overall size** if none of the above is possible. Do not guess
   absolute scale from a photo with no reference.

For every size of a real object, record in the node note where it came from
(measured by the person / from a photo with a card / standard part / assumed)
and how sure you are (high / medium / low). Before the first test print, list
the three to five sizes that matter most for fit and are not measured, and ask
the person to measure them.

## Objects of known size

| Object | Size |
|---|---|
| Bank, ID or transit card (ISO/IEC 7810 ID-1) | 85.60 × 53.98 mm, 0.76 mm thick |
| A4 paper | 210 × 297 mm |
| US Letter paper | 215.9 × 279.4 mm |
| 1 euro coin | Ø 23.25 mm |
| US quarter | Ø 24.26 mm |
| AA battery | about Ø 14.5 × 50.5 mm |
| USB-C plug, metal part | about 8.25 × 2.4 mm (the plastic sleeve behind it varies by cable: measure it) |

## FDM printing: common starting values

| What | Starting value | Notes |
|---|---|---|
| Minimum wall | 1.2 mm | three lines of a 0.4 mm nozzle; thinner walls print but are weak |
| Smallest hole or pin | 2 mm | smaller features lose their shape |
| Steepest overhang without support | 45° from vertical | steeper surfaces need support material or another print orientation |
| Holes printed vertically | come out 0.1–0.3 mm smaller than modelled | check with a test print before relying on a fit |
| Horizontal holes | the top sags | make them a teardrop shape, or print the hole vertical, if the size matters |
| Bottom edges | chamfer at 45° rather than round | a large rounded bottom edge overhangs; a chamfer prints cleanly |

## Fits between FDM-printed parts (per side)

| Fit | Starting gap | Example |
|---|---|---|
| Snug, pushed together by hand | 0.1–0.15 mm | a cap that should stay on |
| Sliding | 0.2–0.3 mm | a lid lip, a drawer |
| Moving parts printed in place | 0.3–0.5 mm | a hinge printed already assembled |

These depend on the printer and the material more than anything else here. If
the fit matters, suggest printing a short test piece with two or three gaps
side by side before the whole part.

## Screws and nuts (metric)

| Size | Clearance hole, ISO 273 fine / medium / coarse | Socket head Ø × height (ISO 4762) | Hex nut across flats × thickness (ISO 4032) |
|---|---|---|---|
| M2 | 2.2 / 2.4 / 2.6 | 3.8 × 2 | 4 × 1.6 |
| M2.5 | 2.7 / 2.9 / 3.1 | 4.5 × 2.5 | 5 × 2 |
| M3 | 3.2 / 3.4 / 3.6 | 5.5 × 3 | 5.5 × 2.4 |
| M4 | 4.3 / 4.5 / 4.8 | 7 × 4 | 7 × 3.2 |
| M5 | 5.3 / 5.5 / 5.8 | 8.5 × 5 | 8 × 4.7 |
| M6 | 6.4 / 6.6 / 7.0 | 10 × 6 | 10 × 5.2 |

For printed parts start from the medium clearance hole and add a little if the
holes come out small. A pocket for a head or a nut needs about 0.2–0.4 mm more
than the sizes above. A threaded heat-set insert needs the hole its maker
specifies: ask for the product, do not guess.
