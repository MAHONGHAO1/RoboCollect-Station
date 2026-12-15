import * as THREE from 'three';
import { MAX_TRAIL, mjToThree } from './twinSync';

export interface ArmLinkRig {
  side: 'left' | 'right';
  basePos: THREE.Vector3;
  upperLen: number;
  foreLen: number;
  baseGroup: THREE.Group;
  upperLink: THREE.Group;
  foreLink: THREE.Group;
  wristGroup: THREE.Group;
  fingerL: THREE.Mesh;
  fingerR: THREE.Mesh;
}

export interface DigitalTwinRig {
  root: THREE.Group;
  profile: string;
  arms: ArmLinkRig[];
  cube: THREE.Mesh;
  tray: THREE.Group;
  targetOrb: THREE.Group;
  targetDropLine: THREE.Line;
  trailLine: THREE.Line;
  trailPositions: Float32Array;
  trailCount: number;
}

function makeMaterials(profile: string) {
  const isAloha = profile === 'aloha_bimanual';
  const bodyColor = isAloha ? 0x525e72 : profile === 'so_arm100' ? 0xdbe3ee : 0xedf1f7;
  const bodyMat = new THREE.MeshStandardMaterial({
    color: bodyColor,
    roughness: isAloha ? 0.32 : 0.28,
    metalness: isAloha ? 0.48 : 0.22,
  });
  const jointMat = new THREE.MeshStandardMaterial({
    color: 0x161b23,
    roughness: 0.34,
    metalness: 0.72,
  });
  const accentMat = new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    emissive: 0x0ea5e9,
    emissiveIntensity: 0.45,
    roughness: 0.25,
    metalness: 0.4,
  });
  return { bodyMat, jointMat, accentMat };
}

function createArmChain(
  side: 'left' | 'right',
  baseMj: [number, number, number],
  upperLen: number,
  foreLen: number,
  radius: number,
  profile: string,
): ArmLinkRig {
  const { bodyMat, jointMat, accentMat } = makeMaterials(profile);
  const basePos = mjToThree(baseMj);
  const baseGroup = new THREE.Group();
  baseGroup.position.copy(basePos);

  const ped = new THREE.Mesh(
    new THREE.CylinderGeometry(radius * 1.65, radius * 1.9, radius * 2.1, 24),
    jointMat,
  );
  ped.position.y = radius * 1.05;
  baseGroup.add(ped);

  const ring = new THREE.Mesh(
    new THREE.TorusGeometry(radius * 1.68, radius * 0.14, 12, 32),
    accentMat,
  );
  ring.rotation.x = Math.PI / 2;
  ring.position.y = radius * 1.85;
  baseGroup.add(ring);

  const upperLink = new THREE.Group();
  const uCyl = new THREE.Mesh(
    new THREE.CylinderGeometry(radius * 0.92, radius * 1.08, upperLen, 20),
    bodyMat,
  );
  uCyl.position.y = upperLen * 0.5;
  upperLink.add(uCyl);
  const shHub = new THREE.Mesh(new THREE.SphereGeometry(radius * 1.25, 18, 16), jointMat);
  upperLink.add(shHub);

  const foreLink = new THREE.Group();
  const fCyl = new THREE.Mesh(
    new THREE.CylinderGeometry(radius * 0.72, radius * 0.88, foreLen, 20),
    bodyMat,
  );
  fCyl.position.y = foreLen * 0.5;
  foreLink.add(fCyl);
  const elHub = new THREE.Mesh(
    new THREE.CylinderGeometry(radius * 1.15, radius * 1.15, radius * 2.1, 20),
    jointMat,
  );
  elHub.rotation.z = Math.PI / 2;
  foreLink.add(elHub);

  const wristGroup = new THREE.Group();
  const wBody = new THREE.Mesh(
    new THREE.BoxGeometry(radius * 2.5, radius * 1.0, radius * 1.4),
    jointMat,
  );
  wristGroup.add(wBody);
  const wLed = new THREE.Mesh(
    new THREE.BoxGeometry(radius * 1.9, radius * 0.25, radius * 1.48),
    accentMat,
  );
  wristGroup.add(wLed);

  const fGeo = new THREE.BoxGeometry(radius * 0.42, radius * 2.0, radius * 0.55);
  const fingerL = new THREE.Mesh(fGeo, bodyMat);
  const fingerR = new THREE.Mesh(fGeo, bodyMat);
  fingerL.position.set(-radius * 0.9, -radius * 1.1, 0);
  fingerR.position.set(radius * 0.9, -radius * 1.1, 0);
  wristGroup.add(fingerL, fingerR);

  return {
    side,
    basePos,
    upperLen,
    foreLen,
    baseGroup,
    upperLink,
    foreLink,
    wristGroup,
    fingerL,
    fingerR,
  };
}

export function buildDigitalTwinRig(profile: string): DigitalTwinRig {
  const root = new THREE.Group();
  const isSo = profile === 'so_arm100';
  const isAloha = profile === 'aloha_bimanual';
  const scale = isSo ? 0.55 : 1.0;

  const grid = new THREE.GridHelper(isSo ? 0.9 : 1.8, isSo ? 18 : 24, 0x2b3444, 0x1a202c);
  root.add(grid);

  const floor = new THREE.Mesh(
    new THREE.PlaneGeometry(isSo ? 1.0 : 2.0, isSo ? 1.0 : 2.0),
    new THREE.MeshStandardMaterial({ color: 0x0d1016, roughness: 0.88, metalness: 0.1 }),
  );
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -0.002;
  root.add(floor);

  const arms: ArmLinkRig[] = isAloha
    ? [
        createArmChain('left', [-0.46, 0, 0.08], 0.26, 0.25, 0.026, profile),
        createArmChain('right', [0.46, 0, 0.08], 0.26, 0.25, 0.026, profile),
      ]
    : isSo
      ? [createArmChain('right', [0, 0, 0.05], 0.17, 0.16, 0.017, profile)]
      : [createArmChain('right', [0, 0, 0.14], 0.36, 0.34, 0.036, profile)];

  for (const arm of arms) {
    root.add(arm.baseGroup, arm.upperLink, arm.foreLink, arm.wristGroup);
  }

  const cubeSize = isSo ? 0.036 : isAloha ? 0.044 : 0.05;
  const cube = new THREE.Mesh(
    new THREE.BoxGeometry(cubeSize, cubeSize, cubeSize),
    new THREE.MeshStandardMaterial({
      color: 0xf43f5e,
      emissive: 0x881337,
      emissiveIntensity: 0.22,
      roughness: 0.32,
    }),
  );
  root.add(cube);

  const tray = new THREE.Group();
  const trayW = cubeSize * 2.5;
  const trayPad = new THREE.Mesh(
    new THREE.BoxGeometry(trayW, 0.006, trayW),
    new THREE.MeshStandardMaterial({
      color: 0x10b981,
      emissive: 0x047857,
      emissiveIntensity: 0.35,
      transparent: true,
      opacity: 0.85,
    }),
  );
  tray.add(trayPad);
  root.add(tray);

  const targetOrb = new THREE.Group();
  const orbR = 0.024 * scale;
  const orbCore = new THREE.Mesh(
    new THREE.SphereGeometry(orbR, 20, 16),
    new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0ea5e9,
      emissiveIntensity: 0.75,
      transparent: true,
      opacity: 0.88,
    }),
  );
  orbCore.userData.isTargetGizmo = true;
  const orbHalo = new THREE.Mesh(
    new THREE.TorusGeometry(orbR * 1.55, orbR * 0.12, 10, 28),
    new THREE.MeshBasicMaterial({ color: 0x7dd3fc, transparent: true, opacity: 0.7 }),
  );
  orbHalo.rotation.x = Math.PI / 2;
  orbHalo.userData.isTargetGizmo = true;
  targetOrb.add(orbCore, orbHalo);
  root.add(targetOrb);

  const dropGeo = new THREE.BufferGeometry().setFromPoints([
    new THREE.Vector3(0, 0, 0),
    new THREE.Vector3(0, 0.2, 0),
  ]);
  const targetDropLine = new THREE.Line(
    dropGeo,
    new THREE.LineDashedMaterial({ color: 0x38bdf8, dashSize: 0.015, gapSize: 0.01, opacity: 0.65, transparent: true }),
  );
  root.add(targetDropLine);

  const trailPositions = new Float32Array(MAX_TRAIL * 3);
  const trailGeo = new THREE.BufferGeometry();
  trailGeo.setAttribute('position', new THREE.BufferAttribute(trailPositions, 3));
  trailGeo.setDrawRange(0, 0);
  const trailLine = new THREE.Line(
    trailGeo,
    new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.75 }),
  );
  root.add(trailLine);

  return {
    root,
    profile,
    arms,
    cube,
    tray,
    targetOrb,
    targetDropLine,
    trailLine,
    trailPositions,
    trailCount: 0,
  };
}
