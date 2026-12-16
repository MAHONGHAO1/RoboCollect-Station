import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { Box, Eye, Hand, RotateCcw, Sparkles } from 'lucide-react';
import { pickText, type Lang } from '../i18n';
import type { Scene3DState, StationCalibrationInfo, TeleopCommand } from '../types';
import { buildDigitalTwinRig, type DigitalTwinRig } from './armMeshBuilder';
import { syncCameraFrustums } from './frustumBuilder';
import { applyCameraPreset, type CamPreset, syncDigitalTwin, threeToMj } from './twinSync';

interface Viewport3DProps {
  lang: Lang;
  robotProfile: string;
  scene3d?: Scene3DState;
  calibration?: StationCalibrationInfo | null;
  onTeleopCommand: (cmd: TeleopCommand) => void;
}

export function Viewport3D({ lang, robotProfile, scene3d, calibration, onTeleopCommand }: Viewport3DProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const scene3dRef = useRef<Scene3DState | undefined>(scene3d);
  const calibRef = useRef<StationCalibrationInfo | null | undefined>(calibration);
  const onCmdRef = useRef(onTeleopCommand);
  const camCtrlRef = useRef<{ cam: THREE.PerspectiveCamera; ctrl: OrbitControls } | null>(null);
  const [webglReady, setWebglReady] = useState(true);
  const [dragging, setDragging] = useState(false);
  const [showFrustums, setShowFrustums] = useState(true);
  const showFrustumsRef = useRef(true);

  scene3dRef.current = scene3d;
  calibRef.current = calibration;
  showFrustumsRef.current = showFrustums;
  onCmdRef.current = onTeleopCommand;

  useEffect(() => {
    const el = hostRef.current;
    if (!el) return;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'high-performance' });
    } catch {
      setWebglReady(false);
      return;
    }
    setWebglReady(true);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setClearColor(0x080a0d, 1);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;
    el.innerHTML = '';
    el.appendChild(renderer.domElement);
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.height = '100%';
    renderer.domElement.style.display = 'block';

    const scene = new THREE.Scene();
    scene.fog = new THREE.Fog(0x080a0d, 2.2, 5.2);
    const cam = new THREE.PerspectiveCamera(42, 16 / 10, 0.02, 20);
    const controls = new OrbitControls(cam, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.maxPolarAngle = Math.PI * 0.49;
    camCtrlRef.current = { cam, ctrl: controls };
    applyCameraPreset(cam, controls, robotProfile, 'persp');

    const hemi = new THREE.HemisphereLight(0xdbeafe, 0x0f172a, 0.9);
    const key = new THREE.DirectionalLight(0xffffff, 1.35);
    key.position.set(1.8, 2.6, 1.5);
    const rim = new THREE.DirectionalLight(0x38bdf8, 0.65);
    rim.position.set(-1.6, 1.4, -1.5);
    scene.add(hemi, key, rim);

    const rig: DigitalTwinRig = buildDigitalTwinRig(robotProfile);
    const frustumGroup = new THREE.Group();
    scene.add(rig.root, frustumGroup);

    const raycaster = new THREE.Raycaster();
    const dragPlane = new THREE.Plane();
    const hitPt = new THREE.Vector3();
    let isDraggingGizmo = false;
    let lastEmitMs = 0;

    const pointerNdc = (ev: PointerEvent) => {
      const rect = renderer.domElement.getBoundingClientRect();
      return new THREE.Vector2(
        ((ev.clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1,
        -((ev.clientY - rect.top) / Math.max(1, rect.height)) * 2 + 1,
      );
    };

    const onPointerDown = (ev: PointerEvent) => {
      raycaster.setFromCamera(pointerNdc(ev), cam);
      const hits = raycaster.intersectObjects(rig.targetOrb.children, true);
      if (hits.length > 0) {
        isDraggingGizmo = true; setDragging(true); controls.enabled = false;
        const normal = ev.shiftKey ? cam.getWorldDirection(new THREE.Vector3()).setY(0).normalize() : new THREE.Vector3(0, 1, 0);
        dragPlane.setFromNormalAndCoplanarPoint(normal, rig.targetOrb.position);
        renderer.domElement.setPointerCapture(ev.pointerId);
      }
    };

    const onPointerMove = (ev: PointerEvent) => {
      if (!isDraggingGizmo) return;
      raycaster.setFromCamera(pointerNdc(ev), cam);
      if (!raycaster.ray.intersectPlane(dragPlane, hitPt)) return;
      const now = performance.now();
      if (now - lastEmitMs < 33) return;
      lastEmitMs = now;
      const [tx, ty, tz] = threeToMj(hitPt);
      onCmdRef.current({ target_x: tx, target_y: ty, target_z: tz, mode: 'teleop' });
    };

    const onPointerUp = (ev: PointerEvent) => {
      if (!isDraggingGizmo) return;
      isDraggingGizmo = false; setDragging(false); controls.enabled = true;
      try { renderer.domElement.releasePointerCapture(ev.pointerId); } catch { /* already released */ }
    };

    renderer.domElement.addEventListener('pointerdown', onPointerDown);
    renderer.domElement.addEventListener('pointermove', onPointerMove);
    renderer.domElement.addEventListener('pointerup', onPointerUp);

    const resize = () => {
      const w = Math.max(240, el.clientWidth);
      const h = Math.max(180, el.clientHeight);
      cam.aspect = w / h;
      cam.updateProjectionMatrix();
      renderer.setSize(w, h, false);
    };
    resize();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(resize) : null;
    ro?.observe(el);

    let rafId = 0;
    const renderLoop = () => {
      syncDigitalTwin(rig, scene3dRef.current);
      syncCameraFrustums(frustumGroup, calibRef.current, scene3dRef.current, showFrustumsRef.current);
      controls.update();
      renderer.render(scene, cam);
      rafId = window.requestAnimationFrame(renderLoop);
    };
    rafId = window.requestAnimationFrame(renderLoop);

    return () => {
      window.cancelAnimationFrame(rafId); ro?.disconnect();
      renderer.domElement.removeEventListener('pointerdown', onPointerDown);
      renderer.domElement.removeEventListener('pointermove', onPointerMove);
      renderer.domElement.removeEventListener('pointerup', onPointerUp);
      controls.dispose(); renderer.dispose(); camCtrlRef.current = null;
    };
  }, [robotProfile]);

  const ee = scene3d?.ee_pos ?? [0.46, 0, 0.3];
  const grip = scene3d?.gripper ?? 0.8;
  const mode = scene3d?.control_mode === 'teleop' ? 'teleop' : 'expert';
  const phase = scene3d?.phase || 'ready';
  const asset = scene3d?.asset_source || 'digital_twin';

  return (
    <div
      data-testid="viewport-3d"
      className="h-full w-full relative overflow-hidden flex flex-col select-none"
      style={{ background: 'var(--bg-viewport)' }}
    >
      {/* Top Foxglove/Rerun Minimal Overlay Chrome */}
      <div className="absolute top-2 left-2 right-2 z-10 flex flex-wrap items-center justify-between gap-1.5 pointer-events-none">
        <div className="flex items-center gap-1.5 pointer-events-auto">
          <span
            className="mono text-[11px] font-semibold px-2 py-0.5 rounded border flex items-center gap-1.5"
            style={{ background: 'rgba(11,13,16,0.82)', borderColor: 'var(--border-strong)', color: '#e6eaf0' }}
          >
            <Box className="w-3 h-3" style={{ color: 'var(--accent)' }} />
            3D TWIN · {robotProfile.toUpperCase()}
          </span>
          <span
            className="mono text-[10px] px-1.5 py-0.5 rounded border"
            style={{
              background: mode === 'teleop' ? 'var(--warn-soft)' : 'var(--accent-soft)',
              borderColor: mode === 'teleop' ? 'var(--warn)' : 'var(--accent)',
              color: mode === 'teleop' ? 'var(--warn)' : 'var(--accent)',
            }}
          >
            {mode === 'teleop' ? 'IK TELEOP' : `AUTO:${phase.toUpperCase()}`}
          </span>
          <span
            className="hidden xl:inline mono text-[10px] px-1.5 py-0.5 rounded border"
            style={{ background: 'rgba(11,13,16,0.75)', borderColor: 'var(--border-subtle)', color: '#98a2b3' }}
          >
            {asset}
          </span>
        </div>

        <div className="flex items-center gap-1 pointer-events-auto">
          {(['persp', 'top', 'side'] as CamPreset[]).map((preset) => (
            <button
              key={preset}
              type="button"
              onClick={() => {
                if (camCtrlRef.current) {
                  applyCameraPreset(camCtrlRef.current.cam, camCtrlRef.current.ctrl, robotProfile, preset);
                }
              }}
              className="mono text-[10px] px-1.5 py-0.5 rounded border cursor-pointer hover:opacity-100 opacity-85"
              style={{ background: 'rgba(17,20,25,0.86)', borderColor: 'var(--border-strong)', color: '#e6eaf0' }}
            >
              {preset.toUpperCase()}
            </button>
          ))}
          <button
            type="button"
            data-testid="toggle-frustums-btn"
            onClick={() => setShowFrustums((v) => !v)}
            className="inline-flex items-center gap-1 mono text-[10px] px-1.5 py-0.5 rounded border cursor-pointer"
            style={{
              background: showFrustums ? 'var(--accent-soft)' : 'rgba(17,20,25,0.86)',
              borderColor: showFrustums ? 'var(--accent)' : 'var(--border-strong)',
              color: showFrustums ? 'var(--accent)' : '#98a2b3',
            }}
          >
            <Eye className="w-3 h-3" />
            FRUSTUM
          </button>
          <button
            type="button"
            data-testid="toggle-teleop-mode-btn"
            onClick={() => onTeleopCommand({ mode: mode === 'teleop' ? 'expert' : 'teleop' })}
            className="inline-flex items-center gap-1 text-[10px] font-medium px-2 py-0.5 rounded border cursor-pointer"
            style={{
              background: mode === 'teleop' ? 'var(--warn-soft)' : 'rgba(17,20,25,0.88)',
              borderColor: mode === 'teleop' ? 'var(--warn)' : 'var(--border-strong)',
              color: mode === 'teleop' ? 'var(--warn)' : '#e6eaf0',
            }}
          >
            {mode === 'teleop' ? <Hand className="w-3 h-3" /> : <Sparkles className="w-3 h-3" />}
            {mode === 'teleop' ? pickText(lang, '切回自动专家', 'Resume Expert') : pickText(lang, '切入 IK 遥操', 'IK Teleop')}
          </button>
          <button
            type="button"
            title={pickText(lang, '复位方块与机械臂', 'Reset Cube & Arm')}
            onClick={() => onTeleopCommand({ reset: true })}
            className="p-1 rounded border cursor-pointer"
            style={{ background: 'rgba(17,20,25,0.88)', borderColor: 'var(--border-strong)', color: '#e6eaf0' }}
          >
            <RotateCcw className="w-3 h-3" />
          </button>
        </div>
      </div>

      {/* Three.js Canvas Host (with graceful test fallback) */}
      <div
        ref={hostRef}
        className={`flex-1 min-h-0 w-full ${dragging ? 'cursor-grabbing' : 'cursor-grab'}`}
      />
      {!webglReady && (
        <div className="absolute inset-0 flex flex-col items-center justify-center text-xs mono text-slate-400">
          <span>3D DIGITAL TWIN ({robotProfile})</span>
          <span className="text-[11px] opacity-75 mt-1">
            EE [{ee.map((v) => v.toFixed(3)).join(', ')}] · GRIP {(grip * 100).toFixed(0)}%
          </span>
        </div>
      )}

      {/* Bottom Spatial Readout + Gripper Slider */}
      <div
        className="absolute bottom-2 left-2 right-2 z-10 flex flex-wrap items-center justify-between gap-2 px-2.5 py-1 rounded border text-[10px]"
        style={{ background: 'rgba(11,13,16,0.84)', borderColor: 'var(--border-subtle)', color: '#98a2b3' }}
      >
        <div className="mono flex items-center gap-3">
          <span>
            EE <strong className="text-sky-400">X</strong> {ee[0].toFixed(3)}{' '}
            <strong className="text-emerald-400">Y</strong> {ee[1].toFixed(3)}{' '}
            <strong className="text-amber-400">Z</strong> {ee[2].toFixed(3)}
          </span>
          <span className="hidden sm:inline opacity-75">
            {pickText(lang, '拖青球遥操 · Shift+拖调Z · WASD/QE微调', 'Drag orb XY · Shift+drag Z · WASD/QE')}
          </span>
        </div>
        <label className="flex items-center gap-1.5 mono">
          <span>{pickText(lang, '夹爪', 'GRIP')}</span>
          <input
            aria-label="Gripper Opening"
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={grip}
            onChange={(e) => onTeleopCommand({ gripper: Number(e.target.value), mode: 'teleop' })}
            className="w-16 accent-sky-400 cursor-pointer"
          />
          <span className="w-7 text-right text-slate-200">{Math.round(grip * 100)}%</span>
        </label>
      </div>
    </div>
  );
}
