import * as THREE from 'three';
import type { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { Scene3DState } from '../types';
import type { DigitalTwinRig } from './armMeshBuilder';

export const MAX_TRAIL = 110;
export type CamPreset = 'persp' | 'top' | 'side';

export function mjToThree(xyz: [number, number, number]): THREE.Vector3 {
  return new THREE.Vector3(xyz[0], xyz[2], -xyz[1]);
}

export function threeToMj(v: THREE.Vector3): [number, number, number] {
  return [Number(v.x.toFixed(4)), Number((-v.z).toFixed(4)), Number(v.y.toFixed(4))];
}

export function applyCameraPreset(
  cam: THREE.PerspectiveCamera,
  controls: OrbitControls,
  profile: string,
  preset: CamPreset,
): void {
  const isSo = profile === 'so_arm100';
  const target = isSo
    ? new THREE.Vector3(0, 0.1, 0.16)
    : profile === 'aloha_bimanual'
      ? new THREE.Vector3(0, 0.16, 0)
      : new THREE.Vector3(0.32, 0.2, 0);
  const scale = isSo ? 0.56 : 1.0;
  if (preset === 'top') {
    cam.position.set(target.x + 0.01, target.y + 1.1 * scale, target.z + 0.25 * scale);
  } else if (preset === 'side') {
    cam.position.set(target.x + 1.05 * scale, target.y + 0.28 * scale, target.z);
  } else {
    cam.position.set(target.x + 0.78 * scale, target.y + 0.58 * scale, target.z + 0.82 * scale);
  }
  controls.target.copy(target);
  controls.update();
}

const UP_Y = new THREE.Vector3(0, 1, 0);

function orientSegment(group: THREE.Group, start: THREE.Vector3, end: THREE.Vector3): void {
  group.position.copy(start);
  const dir = new THREE.Vector3().subVectors(end, start);
  if (dir.length() > 1e-5) {
    group.quaternion.setFromUnitVectors(UP_Y, dir.normalize());
  }
}

function solveTwoBoneElbow(
  shoulder: THREE.Vector3,
  wrist: THREE.Vector3,
  l1: number,
  l2: number,
): THREE.Vector3 {
  const diff = new THREE.Vector3().subVectors(wrist, shoulder);
  const dist = Math.max(0.02, Math.min(l1 + l2 - 0.005, diff.length()));
  const dir = diff.clone().normalize();
  const cosA = THREE.MathUtils.clamp((l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist), -1, 1);
  const sinA = Math.sqrt(Math.max(0, 1 - cosA * cosA));
  const side = new THREE.Vector3().crossVectors(dir, UP_Y);
  if (side.lengthSq() < 1e-6) side.set(1, 0, 0);
  side.normalize();
  const bendDir = new THREE.Vector3().crossVectors(side, dir).normalize();
  return shoulder.clone().addScaledVector(dir, l1 * cosA).addScaledVector(bendDir, l1 * sinA);
}

export function syncDigitalTwin(rig: DigitalTwinRig, scene3d?: Scene3DState): void {
  const cubeMj: [number, number, number] = scene3d?.cube_pos ?? [0.46, -0.14, 0.025];
  const trayMj: [number, number, number] = scene3d?.tray_pos ?? [0.46, 0.16, 0.005];
  rig.cube.position.copy(mjToThree(cubeMj));
  rig.tray.position.copy(mjToThree(trayMj));

  let primaryEe: THREE.Vector3 | null = null;
  for (const arm of rig.arms) {
    const snap = scene3d?.arms?.[arm.side];
    const eeMj: [number, number, number] = snap?.ee_pos ?? scene3d?.ee_pos ?? [0.46, 0, 0.3];
    const grip = snap?.gripper ?? scene3d?.gripper ?? 0.8;
    const shoulder = arm.basePos.clone().add(new THREE.Vector3(0, 0.05, 0));
    const eeThree = mjToThree(eeMj);
    const wristPos = eeThree.clone().add(new THREE.Vector3(0, 0.04, 0));
    const elbow = solveTwoBoneElbow(shoulder, wristPos, arm.upperLen, arm.foreLen);
    orientSegment(arm.upperLink, shoulder, elbow);
    orientSegment(arm.foreLink, elbow, wristPos);
    arm.wristGroup.position.copy(wristPos);
    const spread = 0.01 + grip * (rig.profile === 'so_arm100' ? 0.014 : 0.026);
    arm.fingerL.position.x = -spread;
    arm.fingerR.position.x = spread;
    if (arm.side === 'right' || rig.arms.length === 1) {
      primaryEe = eeThree;
    }
  }

  const tgtMj: [number, number, number] = scene3d?.target_pos ?? scene3d?.ee_pos ?? [0.46, 0, 0.3];
  const tgtThree = mjToThree(tgtMj);
  rig.targetOrb.position.copy(tgtThree);
  const dropPos = rig.targetDropLine.geometry.attributes.position as THREE.BufferAttribute;
  dropPos.setXYZ(0, tgtThree.x, 0.002, tgtThree.z);
  dropPos.setXYZ(1, tgtThree.x, tgtThree.y, tgtThree.z);
  dropPos.needsUpdate = true;
  rig.targetDropLine.computeLineDistances();

  if (primaryEe) {
    const idx = Math.min(rig.trailCount, MAX_TRAIL - 1);
    if (rig.trailCount >= MAX_TRAIL) {
      rig.trailPositions.copyWithin(0, 3);
    } else {
      rig.trailCount += 1;
    }
    rig.trailPositions[idx * 3] = primaryEe.x;
    rig.trailPositions[idx * 3 + 1] = primaryEe.y;
    rig.trailPositions[idx * 3 + 2] = primaryEe.z;
    const attr = rig.trailLine.geometry.attributes.position as THREE.BufferAttribute;
    attr.needsUpdate = true;
    rig.trailLine.geometry.setDrawRange(0, rig.trailCount);
  }
}
