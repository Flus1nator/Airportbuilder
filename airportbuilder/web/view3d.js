/* Gemeinsame Sichtweite der 3D-Ansichten: 4 × 4 km bleiben ganz sichtbar, der Schatten folgt dem Blick. */
import * as THREE from "./vendor/three/three.module.min.js";

const REACH = 4000;                              // Kantenlänge in Metern, die ganz ins Bild passen soll
export const GROUND = REACH * 3;                 // so groß muss der Boden mindestens sein
export const MAX_DISTANCE = REACH * 2.25;        // weiter lässt sich nicht herauszoomen
const SHADOW_HALF = 300;                         // halbe Kante: Der Schattenbereich ist höchstens 600 m breit

/* Sichtweite, Nebel und Zoomgrenze. Wer das verwendet, braucht einen Renderer mit logarithmicDepthBuffer. */
export function applyRange(scene, camera, controls, reach = REACH) {
  camera.far = reach * 3;
  camera.updateProjectionMatrix();
  const color = scene.fog?.color || scene.background;
  scene.fog = new THREE.Fog(color.clone(), reach * 2.25, reach * 3);
  controls.maxDistance = reach * 2.25;
}

/* Abstand vom Blickziel, aus dem alle Ecken des Quaders im Bild liegen. dir zeigt vom Ziel zur Kamera. */
export function fitDistance(box, target, dir, camera) {
  const n = dir.clone().normalize(), right = new THREE.Vector3(0, 1, 0).cross(n).normalize(), up = n.clone().cross(right);
  const th = Math.tan(camera.fov * Math.PI / 360), tw = th * camera.aspect;
  let dist = 0;
  for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
    const p = new THREE.Vector3(x, y, z).sub(target);
    dist = Math.max(dist, p.dot(n) + Math.max(Math.abs(p.dot(right)) / tw, Math.abs(p.dot(up)) / th));
  }
  return dist * 1.05;
}

/* Vor jedem Bild aufrufen: Der Schattenbereich liegt um das Blickziel und wächst mit dem Abstand. Die Richtung der
   Sonne und der Versatz des Schattens in Metern bleiben so, wie die Ansicht sie beim ersten Aufruf eingestellt hatte. */
export function followShadow(sun, camera, controls, least = 60) {
  const cam = sun.shadow.camera, d = sun.userData;
  if (!d.dir) {
    d.dir = sun.position.clone().sub(sun.target.position).normalize();
    d.bias = sun.shadow.bias * (cam.far - cam.near);
  }
  const t = controls.target;
  const half = Math.min(SHADOW_HALF, Math.max(least, camera.position.distanceTo(t) * 0.6));
  if (d.at && d.half === half && d.at.equals(t)) return;
  d.at = t.clone(); d.half = half;
  const back = Math.max(600, half * 2);          // so weit vor dem Ziel, dass auch hohe Türme Schatten werfen
  sun.target.position.copy(t);
  sun.target.updateMatrixWorld();
  sun.position.copy(t).addScaledVector(d.dir, back);
  Object.assign(cam, { left: -half, right: half, top: half, bottom: -half, near: 1, far: back * 2 });
  cam.updateProjectionMatrix();
  sun.shadow.bias = d.bias / (cam.far - cam.near);
}
