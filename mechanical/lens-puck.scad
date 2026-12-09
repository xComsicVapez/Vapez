// Invisible Cam — fingertip lens puck for OV3660 barrel
// OpenSCAD → Export STL → print matte black
// Tune lens_od to your module's metal barrel (measure with calipers).

$fn = 96;

puck_od = 18.0;      // outer look ~ button cam
puck_h = 7.0;
wall = 1.2;
lens_od = 8.2;       // friction bore — measure yours
lens_depth = 4.5;
flex_slot_w = 6.5;
flex_slot_h = 1.2;
bezel = 0.6;         // silver-ring look if painted

difference() {
  union() {
    cylinder(h = puck_h, d = puck_od);
    // slight front lip
    translate([0, 0, puck_h - 0.4])
      cylinder(h = 0.4, d = puck_od - 0.4);
  }
  // lens bore
  translate([0, 0, puck_h - lens_depth])
    cylinder(h = lens_depth + 0.2, d = lens_od);
  // through aperture
  translate([0, 0, -0.1])
    cylinder(h = puck_h + 0.2, d = lens_od - 1.6);
  // flex exit
  translate([-flex_slot_w / 2, puck_od / 2 - wall - 0.2, 1.0])
    cube([flex_slot_w, wall + 2, flex_slot_h]);
  // optional paint channel for metal ring
  translate([0, 0, puck_h - 0.25])
    difference() {
      cylinder(h = 0.3, d = lens_od + 2.4);
      translate([0, 0, -0.1]) cylinder(h = 0.5, d = lens_od + 2.4 - 2 * bezel);
    }
}
