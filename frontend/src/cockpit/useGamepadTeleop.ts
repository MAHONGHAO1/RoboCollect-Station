import { useEffect, useRef, useState } from 'react';
import type { TeleopCommand } from './types';

interface GamepadStatus {
  connected: boolean;
  name: string;
}

interface UseGamepadOptions {
  onTeleop: (cmd: TeleopCommand) => void;
  onToggleRecord: () => void;
  onResetScene: () => void;
}

const DEADZONE = 0.16;

function applyDeadzone(v: number): number {
  return Math.abs(v) < DEADZONE ? 0 : v;
}

export function useGamepadTeleop({
  onTeleop,
  onToggleRecord,
  onResetScene,
}: UseGamepadOptions): GamepadStatus {
  const [status, setStatus] = useState<GamepadStatus>({ connected: false, name: '' });
  const cbRef = useRef({ onTeleop, onToggleRecord, onResetScene });
  cbRef.current = { onTeleop, onToggleRecord, onResetScene };

  useEffect(() => {
    if (typeof navigator === 'undefined' || typeof navigator.getGamepads !== 'function') {
      return;
    }
    let rafId = 0;
    let lastEmit = 0;
    let prevRecBtn = false;
    let prevResetBtn = false;

    const refreshConnection = () => {
      const pads = navigator.getGamepads?.() || [];
      const active = Array.from(pads).find((p): p is Gamepad => Boolean(p && p.connected));
      setStatus(active ? { connected: true, name: active.id.slice(0, 28) } : { connected: false, name: '' });
    };

    const poll = () => {
      const pads = navigator.getGamepads?.() || [];
      const pad = Array.from(pads).find((p): p is Gamepad => Boolean(p && p.connected));
      if (pad) {
        const now = performance.now();
        const recPressed = Boolean(pad.buttons[0]?.pressed);
        const resetPressed = Boolean(pad.buttons[1]?.pressed);
        if (recPressed && !prevRecBtn) cbRef.current.onToggleRecord();
        if (resetPressed && !prevResetBtn) cbRef.current.onResetScene();
        prevRecBtn = recPressed;
        prevResetBtn = resetPressed;

        const dx = applyDeadzone(pad.axes[0] ?? 0);
        const dy = applyDeadzone(-(pad.axes[1] ?? 0));
        const dz = applyDeadzone(-(pad.axes[3] ?? 0));
        const r2 = pad.buttons[7]?.value ?? 0;
        const moving = Math.abs(dx) > 0 || Math.abs(dy) > 0 || Math.abs(dz) > 0 || r2 > 0.08;
        if (moving && now - lastEmit >= 50) {
          lastEmit = now;
          cbRef.current.onTeleop({
            dx,
            dy,
            dz,
            gripper: Number((1 - Math.min(1, r2)).toFixed(2)),
            mode: 'teleop',
          });
        }
      }
      rafId = window.requestAnimationFrame(poll);
    };

    window.addEventListener('gamepadconnected', refreshConnection);
    window.addEventListener('gamepaddisconnected', refreshConnection);
    refreshConnection();
    rafId = window.requestAnimationFrame(poll);

    return () => {
      window.cancelAnimationFrame(rafId);
      window.removeEventListener('gamepadconnected', refreshConnection);
      window.removeEventListener('gamepaddisconnected', refreshConnection);
    };
  }, []);

  return status;
}
