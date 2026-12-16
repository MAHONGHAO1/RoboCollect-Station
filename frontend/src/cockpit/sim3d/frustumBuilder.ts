import * as THREE from 'three';
import type { CameraCalibrationInfo, Scene3DState, StationCalibrationInfo } from '../types';
import { mjToThree } from './twinSync';

function transformCvPointToBase(m: number[][], pt: [number, number, number]): [number, number, number] {
  const [x, y, z] = pt;
  return [
    m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3],
    m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3],
    m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3],
  ];
}

function buildFrustumWireframe(
  cam: CameraCalibrationInfo,
  eeFallback: [number, number, number] | null,
  colorHex: number,
): THREE.Group {
  const grp = new THREE.Group();
  const isEyeInHand = cam.mount_type === 'eye_in_hand';
  const depth = isEyeInHand ? 0.12 : 0.22;
  const fovyRad = THREE.MathUtils.degToRad(cam.fovy_deg || 48);
  const aspect = Math.max(0.5, (cam.width || 320) / Math.max(1, cam.height || 240));
  const halfH = Math.tan(fovyRad * 0.5) * depth;
  const halfW = halfH * aspect;

  let m = cam.extrinsics_4x4;
  if (!Array.isArray(m) || m.length < 3 || m[0].length < 4) {
    m = [
      [1, 0, 0, 0.6],
      [0, 1, 0, 0],
      [0, 0, 1, 0.45],
      [0, 0, 0, 1],
    ];
  }
  let apexMj: [number, number, number];
  let farCornersMj: Array<[number, number, number]>;
  if (isEyeInHand && eeFallback) {
    const [ex, ey, ez] = eeFallback;
    const tx = m[0][3] || 0;
    const ty = m[1][3] || 0;
    const tz = m[2][3] || 0;
    apexMj = [ex + tx, ey + ty, ez + Math.abs(tz) * 0.4];
    farCornersMj = [
      [apexMj[0] - halfW, apexMj[1] - halfH, apexMj[2] - depth],
      [apexMj[0] + halfW, apexMj[1] - halfH, apexMj[2] - depth],
      [apexMj[0] + halfW, apexMj[1] + halfH, apexMj[2] - depth],
      [apexMj[0] - halfW, apexMj[1] + halfH, apexMj[2] - depth],
    ];
  } else {
    apexMj = transformCvPointToBase(m, [0, 0, 0]);
    const cvCorners: Array<[number, number, number]> = [
      [-halfW, -halfH, depth],
      [halfW, -halfH, depth],
      [halfW, halfH, depth],
      [-halfW, halfH, depth],
    ];
    farCornersMj = cvCorners.map((pt) => transformCvPointToBase(m, pt));
  }

  const apex = mjToThree(apexMj);
  const corners = farCornersMj.map((pt) => mjToThree(pt));
  const segPts: THREE.Vector3[] = [];
  for (let i = 0; i < 4; i++) {
    segPts.push(apex, corners[i]);
    segPts.push(corners[i], corners[(i + 1) % 4]);
  }
  const lineGeo = new THREE.BufferGeometry().setFromPoints(segPts);
  const lineMat = new THREE.LineBasicMaterial({ color: colorHex, transparent: true, opacity: 0.78 });
  grp.add(new THREE.LineSegments(lineGeo, lineMat));

  const body = new THREE.Mesh(
    new THREE.BoxGeometry(0.024, 0.016, 0.018),
    new THREE.MeshStandardMaterial({
      color: colorHex,
      emissive: colorHex,
      emissiveIntensity: 0.4,
      roughness: 0.3,
    }),
  );
  body.position.copy(apex);
  grp.add(body);
  return grp;
}

export function syncCameraFrustums(
  container: THREE.Group,
  calibration?: StationCalibrationInfo | null,
  scene3d?: Scene3DState,
  visible = true,
): void {
  while (container.children.length > 0) {
    const child = container.children[0];
    container.remove(child);
  }
  container.visible = visible;
  if (!visible || !calibration?.cameras) return;

  for (const [camKey, cam] of Object.entries(calibration.cameras)) {
    const isEyeInHand = cam.mount_type === 'eye_in_hand';
    const colorHex = isEyeInHand ? 0xf59e0b : 0x38bdf8;
    let eePos: [number, number, number] | null = null;
    if (isEyeInHand) {
      if (cam.parent_frame === 'left_ee' && scene3d?.arms?.left?.ee_pos) {
        eePos = scene3d.arms.left.ee_pos;
      } else if (cam.parent_frame === 'right_ee' && scene3d?.arms?.right?.ee_pos) {
        eePos = scene3d.arms.right.ee_pos;
      } else {
        eePos = scene3d?.ee_pos ?? [0.46, 0, 0.3];
      }
    }
    const frustum = buildFrustumWireframe(cam, eePos, colorHex);
    frustum.name = camKey;
    container.add(frustum);
  }
}
