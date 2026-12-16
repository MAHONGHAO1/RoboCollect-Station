import { describe, expect, it, vi } from 'vitest';
import * as THREE from 'three';
import { render, waitFor } from '@testing-library/react';
import { buildDigitalTwinRig } from './armMeshBuilder';
import { syncCameraFrustums } from './frustumBuilder';
import { syncDigitalTwin, threeToMj } from './twinSync';
import { useGamepadTeleop } from '../useGamepadTeleop';
import { applyBrowserTeleop, createBrowserArmState, stepBrowserScene3d } from '../../demo/browserKinematics';
import { buildStaticCalibration } from '../../demo/staticCalibration';
import { renderStaticCameraSvg } from '../../demo/staticFrames';

function GamepadHarness({
  onTeleop,
  onRec,
  onReset,
}: {
  onTeleop: (c: unknown) => void;
  onRec: () => void;
  onReset: () => void;
}) {
  const pad = useGamepadTeleop({ onTeleop, onToggleRecord: onRec, onResetScene: onReset });
  return <div data-testid="pad-status">{pad.connected ? pad.name : 'none'}</div>;
}

describe('3D digital twin, browser IK kinematics, and WebGamepad teleop', () => {
  it('builds and syncs Three.js digital twin rigs for Panda, SO-ARM100, and ALOHA', () => {
    for (const profile of ['franka_panda', 'so_arm100', 'aloha_bimanual'] as const) {
      const rig = buildDigitalTwinRig(profile);
      expect(rig.arms.length).toBe(profile === 'aloha_bimanual' ? 2 : 1);
      const armState = createBrowserArmState(profile);
      const phases = new Set<string>();
      for (let tick = 0; tick < 90; tick += 8) {
        const scene3d = stepBrowserScene3d(armState, tick, 'mujoco_arm');
        phases.add(scene3d.phase || '');
        syncDigitalTwin(rig, scene3d);
        const frontSvg = renderStaticCameraSvg('observation.images.cam_front', tick, false, scene3d);
        const wristSvg = renderStaticCameraSvg('observation.images.cam_wrist', tick, tick === 8, scene3d);
        expect(frontSvg).toContain('data:image/svg+xml');
        expect(wristSvg).toContain('data:image/svg+xml');
      }
      expect(phases.size).toBeGreaterThanOrEqual(4);
      expect(rig.trailCount).toBeGreaterThan(0);

      const frustumGroup = new THREE.Group();
      const cal = buildStaticCalibration(profile);
      const lastScene = stepBrowserScene3d(armState, 20, 'mujoco_arm');
      syncCameraFrustums(frustumGroup, cal, lastScene, true);
      expect(frustumGroup.children.length).toBe(Object.keys(cal.cameras).length);
      syncCameraFrustums(frustumGroup, cal, lastScene, false);
      expect(frustumGroup.visible).toBe(false);

      applyBrowserTeleop(armState, { target_x: 0.35, target_y: 0.05, target_z: 0.15, gripper: 0.1 });
      expect(armState.controlMode).toBe('teleop');
      applyBrowserTeleop(armState, { dx: 0.5, dy: -0.5, dz: 0.2 });
      stepBrowserScene3d(armState, 100, 'mujoco_arm');
      applyBrowserTeleop(armState, { mode: 'expert', reset: true });
      expect(armState.controlMode).toBe('expert');
    }
    const back = threeToMj(new THREE.Vector3(0.4, 0.25, -0.1));
    expect(back).toEqual([0.4, 0.1, 0.25]);
  });

  it('reads connected WebGamepad sticks, triggers, and buttons', async () => {
    const onTeleop = vi.fn();
    const onRec = vi.fn();
    const onReset = vi.fn();
    const fakePad = {
      id: 'Xbox Wireless Controller',
      connected: true,
      axes: [0.6, -0.5, 0, -0.4],
      buttons: Array.from({ length: 12 }, (_, idx) => ({
        pressed: idx === 0 || idx === 1,
        value: idx === 7 ? 0.8 : idx === 0 || idx === 1 ? 1 : 0,
      })),
    };
    Object.defineProperty(navigator, 'getGamepads', {
      configurable: true,
      value: () => [fakePad],
    });

    const { getByTestId, unmount } = render(
      <GamepadHarness onTeleop={onTeleop} onRec={onRec} onReset={onReset} />,
    );
    await waitFor(() => {
      expect(getByTestId('pad-status')).toHaveTextContent('Xbox Wireless Controller');
    });
    await waitFor(() => {
      expect(onRec).toHaveBeenCalled();
      expect(onReset).toHaveBeenCalled();
      expect(onTeleop).toHaveBeenCalled();
    });
    unmount();
  });
});
