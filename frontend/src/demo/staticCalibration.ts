import type {
  LiveCharucoDetectResult,
  StationCalibrationInfo,
  SyncStatus,
  VirtualCharucoResult,
} from '../cockpit/types';

export function buildStaticSyncStatus(adapterId: string): SyncStatus {
  const isPhysics = adapterId === 'mujoco_arm';
  return {
    mode: isPhysics ? 'mujoco_step_lock' : 'synthetic_lockstep',
    clock_source: 'monotonic_ns',
    latest_skew_ms: 0.0,
    max_skew_ms: 0.0,
    ideal_threshold_ms: 15.0,
    degraded_threshold_ms: 80.0,
    stale_threshold_ms: 500.0,
    status: 'synchronized',
    degraded_frames: 0,
    stale_frames: 0,
  };
}

export function buildStaticCalibration(robotType: string): StationCalibrationInfo {
  const isAloha = robotType === 'aloha_bimanual';
  const kStd = [
    [325.9, 0, 180],
    [0, 325.9, 135],
    [0, 0, 1],
  ];
  const tFront = [
    [0.0, -0.52, -0.854, 1.05],
    [-1.0, 0.0, 0.0, 0.0],
    [0.0, 0.854, -0.52, 0.62],
    [0, 0, 0, 1],
  ];
  const tWrist = [
    [1, 0, 0, 0.04],
    [0, 1, 0, 0.0],
    [0, 0, 1, 0.03],
    [0, 0, 0, 1],
  ];

  if (isAloha) {
    return {
      schema_version: 1,
      source: 'mujoco_ground_truth',
      robot_type: robotType,
      calibrated_at_iso: new Date().toISOString(),
      cameras: {
        'observation.images.cam_high': {
          mount_type: 'eye_to_hand',
          parent_frame: 'base',
          width: 288,
          height: 216,
          intrinsics_k: kStd,
          distortion_model: 'plumb_bob',
          dist_coeffs: [0, 0, 0, 0, 0],
          extrinsics_4x4: [
            [1, 0, 0, 0.0],
            [0, -0.45, -0.893, 0.72],
            [0, 0.893, -0.45, 0.78],
            [0, 0, 0, 1],
          ],
          reprojection_error_px: 0.0,
          fovy_deg: 48,
        },
        'observation.images.cam_left_wrist': {
          mount_type: 'eye_in_hand',
          parent_frame: 'left_ee',
          width: 288,
          height: 216,
          intrinsics_k: kStd,
          distortion_model: 'plumb_bob',
          dist_coeffs: [0, 0, 0, 0, 0],
          extrinsics_4x4: tWrist,
          reprojection_error_px: 0.0,
          fovy_deg: 58,
        },
        'observation.images.cam_right_wrist': {
          mount_type: 'eye_in_hand',
          parent_frame: 'right_ee',
          width: 288,
          height: 216,
          intrinsics_k: kStd,
          distortion_model: 'plumb_bob',
          dist_coeffs: [0, 0, 0, 0, 0],
          extrinsics_4x4: tWrist,
          reprojection_error_px: 0.0,
          fovy_deg: 58,
        },
      },
    };
  }

  return {
    schema_version: 1,
    source: 'mujoco_ground_truth',
    robot_type: robotType,
    calibrated_at_iso: new Date().toISOString(),
    cameras: {
      'observation.images.cam_front': {
        mount_type: 'eye_to_hand',
        parent_frame: 'base',
        width: 360,
        height: 270,
        intrinsics_k: kStd,
        distortion_model: 'plumb_bob',
        dist_coeffs: [0, 0, 0, 0, 0],
        extrinsics_4x4: tFront,
        reprojection_error_px: 0.0,
        fovy_deg: 45,
      },
      'observation.images.cam_wrist': {
        mount_type: 'eye_in_hand',
        parent_frame: 'ee',
        width: 360,
        height: 270,
        intrinsics_k: kStd,
        distortion_model: 'plumb_bob',
        dist_coeffs: [0, 0, 0, 0, 0],
        extrinsics_4x4: tWrist,
        reprojection_error_px: 0.0,
        fovy_deg: 58,
      },
    },
  };
}

export function buildStaticVerifyResult(robotId: string): VirtualCharucoResult {
  return {
    passed: true,
    robot_id: robotId,
    eye_to_hand: {
      translation_error_mm: 1.822,
      rotation_error_deg: 0.102,
      reprojection_error_px: 0.1665,
      corners_detected: 24,
    },
    eye_in_hand_ax_xb: {
      poses_used: 8,
      translation_error_mm: 0.47,
      rotation_error_deg: 0.136,
      mean_reprojection_error_px: 0.1228,
    },
  };
}

export function buildStaticDetectResult(camKeys: string[]): LiveCharucoDetectResult {
  const cameras: Record<string, { detected: boolean; num_corners: number; num_markers: number }> = {};
  for (const key of camKeys) {
    cameras[key] = { detected: false, num_corners: 0, num_markers: 0 };
  }
  return { cameras };
}
