import type { Scene3DState, TeleopCommand } from '../cockpit/types';

export type Vec3 = [number, number, number];

export interface BrowserArmState {
  activeEnv: string;
  controlMode: 'expert' | 'teleop';
  targetPos: Vec3;
  eePos: Vec3;
  cubePos: Vec3;
  gripper: number;
  holdingCube: boolean;
}

interface ProfileGeom {
  cube0: Vec3;
  tray: Vec3;
  home: Vec3;
  min: Vec3;
  max: Vec3;
  lift: number;
}

function getProfileGeom(activeEnv: string): ProfileGeom {
  if (activeEnv === 'so_arm100') {
    return {
      cube0: [-0.09, -0.22, 0.019],
      tray: [0.09, -0.22, 0.005],
      home: [0.0, -0.22, 0.17],
      min: [-0.21, -0.33, 0.035],
      max: [0.21, -0.11, 0.3],
      lift: 0.11,
    };
  }
  if (activeEnv === 'aloha_bimanual') {
    return {
      cube0: [-0.14, 0.01, 0.025],
      tray: [0.14, 0.01, 0.005],
      home: [0.22, 0.0, 0.24],
      min: [-0.35, -0.22, 0.06],
      max: [0.35, 0.24, 0.42],
      lift: 0.16,
    };
  }
  return {
    cube0: [0.47, -0.15, 0.026],
    tray: [0.47, 0.17, 0.005],
    home: [0.47, 0.0, 0.34],
    min: [0.24, -0.32, 0.055],
    max: [0.68, 0.32, 0.58],
    lift: 0.18,
  };
}

export function createBrowserArmState(activeEnv = 'franka_panda'): BrowserArmState {
  const g = getProfileGeom(activeEnv);
  return {
    activeEnv,
    controlMode: 'expert',
    targetPos: [...g.home],
    eePos: [...g.home],
    cubePos: [...g.cube0],
    gripper: 1.0,
    holdingCube: false,
  };
}

function lerp3(a: Vec3, b: Vec3, t: number): Vec3 {
  const s = Math.max(0, Math.min(1, t));
  const e = s * s * (3 - 2 * s);
  return [a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e, a[2] + (b[2] - a[2]) * e];
}

function clamp3(v: Vec3, min: Vec3, max: Vec3): Vec3 {
  return [
    Math.max(min[0], Math.min(max[0], v[0])),
    Math.max(min[1], Math.min(max[1], v[1])),
    Math.max(min[2], Math.min(max[2], v[2])),
  ];
}

export function applyBrowserTeleop(arm: BrowserArmState, cmd: TeleopCommand): void {
  const g = getProfileGeom(arm.activeEnv);
  if (cmd.reset) {
    arm.cubePos = [...g.cube0];
    arm.targetPos = [...g.home];
    arm.eePos = [...g.home];
    arm.gripper = 1.0;
    arm.holdingCube = false;
  }
  if (cmd.mode) arm.controlMode = cmd.mode;
  if (cmd.target_x !== undefined && cmd.target_y !== undefined && cmd.target_z !== undefined) {
    arm.targetPos = clamp3([cmd.target_x, cmd.target_y, cmd.target_z], g.min, g.max);
    if (!cmd.mode) arm.controlMode = 'teleop';
  } else if (cmd.dx || cmd.dy || cmd.dz) {
    const s = arm.activeEnv === 'so_arm100' ? 0.02 : 0.03;
    arm.targetPos = clamp3(
      [arm.targetPos[0] + (cmd.dx || 0) * s, arm.targetPos[1] + (cmd.dy || 0) * s, arm.targetPos[2] + (cmd.dz || 0) * s],
      g.min,
      g.max,
    );
    if (!cmd.mode) arm.controlMode = 'teleop';
  }
  if (cmd.gripper !== undefined) {
    arm.gripper = Math.max(0, Math.min(1, cmd.gripper));
    if (!cmd.mode) arm.controlMode = 'teleop';
  }
}

export function stepBrowserScene3d(
  arm: BrowserArmState,
  tick: number,
  adapterId: string,
): Scene3DState {
  const g = getProfileGeom(arm.activeEnv);
  let phase = 'teleop';
  if (arm.controlMode === 'expert') {
    const cyc = (tick * 0.1) % 8.4;
    const aboveC: Vec3 = [g.cube0[0], g.cube0[1], g.cube0[2] + g.lift];
    const atC: Vec3 = [g.cube0[0], g.cube0[1], g.cube0[2] + 0.02];
    const aboveT: Vec3 = [g.tray[0], g.tray[1], g.cube0[2] + g.lift];
    const atT: Vec3 = [g.tray[0], g.tray[1], g.cube0[2] + 0.03];
    if (cyc < 1.2) {
      arm.targetPos = lerp3(g.home, aboveC, cyc / 1.2);
      arm.gripper = 1.0;
      arm.holdingCube = false;
      arm.cubePos = [...g.cube0];
      phase = 'approach';
    } else if (cyc < 2.2) {
      arm.targetPos = lerp3(aboveC, atC, (cyc - 1.2) / 1.0);
      arm.gripper = 1.0;
      phase = 'descend';
    } else if (cyc < 2.9) {
      arm.targetPos = atC;
      arm.gripper = 0.05;
      arm.holdingCube = true;
      phase = 'grasp';
    } else if (cyc < 3.9) {
      arm.targetPos = lerp3(atC, aboveC, (cyc - 2.9) / 1.0);
      arm.gripper = 0.05;
      phase = 'lift';
    } else if (cyc < 5.3) {
      arm.targetPos = lerp3(aboveC, aboveT, (cyc - 3.9) / 1.4);
      arm.gripper = 0.05;
      phase = 'transport';
    } else if (cyc < 6.3) {
      arm.targetPos = lerp3(aboveT, atT, (cyc - 5.3) / 1.0);
      arm.gripper = 0.05;
      phase = 'lower';
    } else if (cyc < 7.0) {
      arm.targetPos = atT;
      arm.gripper = 1.0;
      arm.holdingCube = false;
      arm.cubePos = [g.tray[0], g.tray[1], g.cube0[2]];
      phase = 'release';
    } else {
      arm.targetPos = lerp3(atT, g.home, (cyc - 7.0) / 1.4);
      arm.gripper = 1.0;
      phase = 'retract';
    }
  }

  arm.eePos = [
    arm.eePos[0] + (arm.targetPos[0] - arm.eePos[0]) * 0.42,
    arm.eePos[1] + (arm.targetPos[1] - arm.eePos[1]) * 0.42,
    arm.eePos[2] + (arm.targetPos[2] - arm.eePos[2]) * 0.42,
  ];
  const dist = Math.hypot(
    arm.eePos[0] - arm.cubePos[0],
    arm.eePos[1] - arm.cubePos[1],
    arm.eePos[2] - arm.cubePos[2],
  );
  if (arm.controlMode === 'teleop') {
    if (arm.gripper < 0.35 && dist < 0.075) arm.holdingCube = true;
    if (arm.gripper > 0.5) arm.holdingCube = false;
  }
  if (arm.holdingCube) {
    arm.cubePos = [...arm.eePos];
  } else if (arm.cubePos[2] > g.cube0[2]) {
    arm.cubePos = [arm.cubePos[0], arm.cubePos[1], Math.max(g.cube0[2], arm.cubePos[2] - 0.03)];
  }

  const leftArm: Vec3 = [-Math.abs(arm.eePos[0]) * 0.5 - 0.08, arm.eePos[1], arm.eePos[2]];
  return {
    robot_profile: adapterId === 'synthetic' ? 'franka_panda' : arm.activeEnv,
    asset_source: 'browser_3d_ik',
    control_mode: arm.controlMode,
    phase,
    ee_pos: arm.eePos.map((v) => Number(v.toFixed(4))) as Vec3,
    target_pos: arm.targetPos.map((v) => Number(v.toFixed(4))) as Vec3,
    gripper: Number(arm.gripper.toFixed(2)),
    arms:
      arm.activeEnv === 'aloha_bimanual'
        ? {
            left: { ee_pos: leftArm, target_pos: leftArm, gripper: 1 - arm.gripper * 0.5 },
            right: { ee_pos: arm.eePos, target_pos: arm.targetPos, gripper: arm.gripper },
          }
        : { right: { ee_pos: arm.eePos, target_pos: arm.targetPos, gripper: arm.gripper } },
    cube_pos: arm.cubePos.map((v) => Number(v.toFixed(4))) as Vec3,
    tray_pos: g.tray,
    held_by_arm: arm.holdingCube ? 'right' : '',
    workspace_min: g.min,
    workspace_max: g.max,
  };
}
