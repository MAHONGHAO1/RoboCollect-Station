"""Offline-safe studio-lit procedural MJCF models for Panda, SO-ARM100, and ALOHA."""

from __future__ import annotations

from .profiles import RobotProfile

_STUDIO_ASSETS = """
  <visual>
    <global offwidth="1280" offheight="960"/>
    <headlight diffuse="0.45 0.48 0.54" ambient="0.22 0.24 0.28" specular="0.3 0.3 0.3"/>
    <quality shadowsize="2048"/>
  </visual>
  <asset>
    <texture type="skybox" builtin="gradient" rgb1="0.09 0.11 0.14" rgb2="0.03 0.04 0.06"
             width="256" height="256"/>
    <texture name="bench_grid" type="2d" builtin="checker" rgb1="0.11 0.13 0.17"
             rgb2="0.14 0.16 0.21" width="512" height="512" mark="edge" markrgb="0.20 0.24 0.30"/>
    <material name="bench_mat" texture="bench_grid" texrepeat="10 10" reflectance="0.08"/>
    <material name="arm_white" rgba="0.88 0.90 0.93 1" specular="0.45" shininess="0.6"/>
    <material name="arm_dark" rgba="0.16 0.19 0.24 1" specular="0.6" shininess="0.7"/>
    <material name="arm_accent" rgba="0.22 0.74 0.97 1" specular="0.5" shininess="0.6"/>
    <material name="cube_mat" rgba="0.96 0.28 0.36 1" specular="0.3" shininess="0.4"/>
    <material name="tray_mat" rgba="0.06 0.72 0.51 0.85" specular="0.2"/>
  </asset>
"""


def _common_props(profile: RobotProfile) -> str:
    cx, cy, cz = profile.cube_start
    ch = profile.cube_half_size
    tx, ty, tz = profile.tray_pos
    ts = max(0.05, ch * 2.6)
    return f"""
    <light pos="0.8 -0.6 1.8" dir="-0.4 0.3 -1" diffuse="0.95 0.96 1.0" castshadow="true"/>
    <light pos="-0.7 0.7 1.4" dir="0.4 -0.4 -1" diffuse="0.35 0.45 0.60" castshadow="false"/>
    <geom name="bench_floor" type="plane" size="2.0 2.0 0.05" material="bench_mat"
          friction="1.0 0.005 0.0001"/>
    <body name="rc_tray" pos="{tx:.4f} {ty:.4f} {tz:.4f}">
      <geom type="box" size="{ts:.4f} {ts:.4f} 0.004" material="tray_mat"/>
    </body>
    <body name="rc_cube" pos="{cx:.4f} {cy:.4f} {cz:.4f}">
      <freejoint name="rc_cube_joint"/>
      <geom name="rc_cube_geom" type="box" size="{ch:.4f} {ch:.4f} {ch:.4f}"
            material="cube_mat" mass="0.06" condim="4" friction="1.4 0.02 0.001"/>
    </body>
"""


def _panda_xml(profile: RobotProfile) -> str:
    return f"""<mujoco model="robocollect_franka_panda">
  <option timestep="0.008" integrator="implicitfast" gravity="0 0 -9.81"/>
  {_STUDIO_ASSETS}
  <worldbody>
    <camera name="rc_front" pos="1.15 -0.78 0.74" xyaxes="0.56 0.83 0 -0.40 0.27 0.88" fovy="42"/>
    {_common_props(profile)}
    <body name="link0" pos="0 0 0">
      <geom type="cylinder" size="0.075 0.07" pos="0 0 0.07" material="arm_dark"/>
      <body name="link1" pos="0 0 0.14">
        <joint name="joint1" type="hinge" axis="0 0 1" range="-2.89 2.89" damping="4"/>
        <geom type="capsule" fromto="0 0 0 0 0 0.19" size="0.055" material="arm_white"/>
        <body name="link2" pos="0 0 0.19">
          <joint name="joint2" type="hinge" axis="0 1 0" range="-1.76 1.76" damping="4"/>
          <geom type="capsule" fromto="0 0 0 0 0 0.22" size="0.05" material="arm_white"/>
          <body name="link3" pos="0 0 0.22">
            <joint name="joint3" type="hinge" axis="0 0 1" range="-2.89 2.89" damping="3"/>
            <geom type="capsule" fromto="0 0 0 0.04 0 0.14" size="0.046" material="arm_dark"/>
            <body name="link4" pos="0.04 0 0.14">
              <joint name="joint4" type="hinge" axis="0 -1 0" range="-3.07 -0.07" damping="3"/>
              <geom type="capsule" fromto="0 0 0 0 0 0.22" size="0.044" material="arm_white"/>
              <body name="link5" pos="0 0 0.22">
                <joint name="joint5" type="hinge" axis="0 0 1" range="-2.89 2.89" damping="2"/>
                <geom type="capsule" fromto="0 0 0 0 0 0.16" size="0.038" material="arm_white"/>
                <body name="link6" pos="0 0 0.16">
                  <joint name="joint6" type="hinge" axis="0 1 0" range="-0.02 3.75" damping="2"/>
                  <geom type="capsule" fromto="0 0 0 0.06 0 0.04" size="0.035" material="arm_dark"/>
                  <body name="hand" pos="0.06 0 0.04">
                    <joint name="joint7" type="hinge" axis="0 0 1" range="-2.89 2.89" damping="1"/>
                    <geom type="box" size="0.022 0.06 0.022" pos="0 0 0.02" material="arm_accent"/>
                    <site name="rc_ee" pos="0 0 0.095" size="0.012" rgba="0.22 0.74 0.97 0.7"/>
                    <camera name="rc_wrist" pos="0.05 0 0.01" xyaxes="0 1 0 1 0 0" fovy="68"/>
                    <body name="left_finger" pos="0 0.035 0.065">
                      <joint name="finger_joint1" type="slide" axis="0 1 0"
                             range="0 0.04" damping="2"/>
                      <geom type="box" size="0.01 0.008 0.032" material="arm_dark"/>
                    </body>
                    <body name="right_finger" pos="0 -0.035 0.065">
                      <joint name="finger_joint2" type="slide" axis="0 -1 0"
                             range="0 0.04" damping="2"/>
                      <geom type="box" size="0.01 0.008 0.032" material="arm_dark"/>
                    </body>
                  </body>
                </body>
              </body>
            </body>
          </body>
        </body>
      </body>
    </body>
  </worldbody>
  <actuator>
    <position name="a1" joint="joint1" kp="180" ctrlrange="-2.89 2.89"/>
    <position name="a2" joint="joint2" kp="180" ctrlrange="-1.76 1.76"/>
    <position name="a3" joint="joint3" kp="140" ctrlrange="-2.89 2.89"/>
    <position name="a4" joint="joint4" kp="140" ctrlrange="-3.07 -0.07"/>
    <position name="a5" joint="joint5" kp="100" ctrlrange="-2.89 2.89"/>
    <position name="a6" joint="joint6" kp="100" ctrlrange="-0.02 3.75"/>
    <position name="a7" joint="joint7" kp="80" ctrlrange="-2.89 2.89"/>
    <general name="a8" joint="finger_joint1" ctrlrange="0 255"
             gainprm="0.004 0 0" biasprm="0 -25 -2" forcerange="-40 40"/>
  </actuator>
  <keyframe>
    <key name="home" qpos="0 0.25 0 -1.65 0 1.85 0.0 0.03 0.03 0.47 -0.15 0.026 1 0 0 0"
         ctrl="0 0.25 0 -1.65 0 1.85 0.0 200"/>
  </keyframe>
</mujoco>"""


def _so100_xml(profile: RobotProfile) -> str:
    return f"""<mujoco model="robocollect_so_arm100">
  <option timestep="0.008" integrator="implicitfast" gravity="0 0 -9.81"/>
  {_STUDIO_ASSETS}
  <worldbody>
    <camera name="rc_front" pos="0.38 -0.54 0.34" xyaxes="0.80 0.60 0 -0.28 0.37 0.88" fovy="44"/>
    {_common_props(profile)}
    <body name="Base" pos="0 0 0">
      <geom type="cylinder" size="0.042 0.035" pos="0 0 0.035" material="arm_dark"/>
      <body name="Rotation_Pitch" pos="0 0 0.07">
        <joint name="Rotation" type="hinge" axis="0 0 1" range="-1.92 1.92" damping="2"/>
        <geom type="box" size="0.028 0.028 0.025" material="arm_accent"/>
        <body name="Upper_Arm" pos="0 0 0.025">
          <joint name="Pitch" type="hinge" axis="1 0 0" range="-3.1 0.2" damping="2"/>
          <geom type="capsule" fromto="0 0 0 0 0 0.14" size="0.020" material="arm_white"/>
          <body name="Lower_Arm" pos="0 0 0.14">
            <joint name="Elbow" type="hinge" axis="1 0 0" range="-0.2 3.1" damping="1.5"/>
            <geom type="capsule" fromto="0 0 0 0 -0.13 0" size="0.017" material="arm_white"/>
            <body name="Wrist_Pitch_Roll" pos="0 -0.13 0">
              <joint name="Wrist_Pitch" type="hinge" axis="1 0 0" range="-1.65 1.65" damping="1"/>
              <geom type="box" size="0.018 0.022 0.016" material="arm_dark"/>
              <body name="Fixed_Jaw" pos="0 -0.04 0">
                <joint name="Wrist_Roll" type="hinge" axis="0 1 0" range="-2.7 2.7" damping="1"/>
                <geom type="box" size="0.012 0.035 0.012" pos="0 -0.03 0" material="arm_accent"/>
                <site name="rc_ee" pos="0 -0.065 0" size="0.009" rgba="0.22 0.74 0.97 0.7"/>
                <camera name="rc_wrist" pos="0 0.02 0.068"
                        xyaxes="-1 0 0 0 0.22 0.975" fovy="68"/>
                <body name="Moving_Jaw" pos="0 -0.03 -0.014">
                  <joint name="Jaw" type="hinge" axis="1 0 0" range="-0.17 1.75" damping="0.8"/>
                  <geom type="box" size="0.010 0.03 0.006" pos="0 -0.02 0" material="arm_dark"/>
                </body>
              </body>
            </body>
          </body>
        </body>
      </body>
    </body>
  </worldbody>
  <actuator>
    <position name="Rotation" joint="Rotation" kp="60" ctrlrange="-1.92 1.92"/>
    <position name="Pitch" joint="Pitch" kp="60" ctrlrange="-3.1 0.2"/>
    <position name="Elbow" joint="Elbow" kp="50" ctrlrange="-0.2 3.1"/>
    <position name="Wrist_Pitch" joint="Wrist_Pitch" kp="35" ctrlrange="-1.65 1.65"/>
    <position name="Wrist_Roll" joint="Wrist_Roll" kp="30" ctrlrange="-2.7 2.7"/>
    <position name="Jaw" joint="Jaw" kp="25" ctrlrange="-0.17 1.75"/>
  </actuator>
  <keyframe>
    <key name="home" qpos="0 -0.55 1.15 0.65 0 0.6 -0.09 -0.22 0.019 1 0 0 0"
         ctrl="0 -0.55 1.15 0.65 0 0.6"/>
  </keyframe>
</mujoco>"""


def _aloha_arm_xml(side: str, x_base: float, sign: float) -> str:
    s18, s16, s04, s03, s01 = sign * 0.18, sign * 0.16, sign * 0.04, sign * 0.03, sign * 0.01
    return f"""
    <body name="{side}/base" pos="{x_base:.3f} 0 0">
      <geom type="cylinder" size="0.048 0.04" pos="0 0 0.04" material="arm_dark"/>
      <body name="{side}/shoulder_link" pos="0 0 0.08">
        <joint name="{side}/waist" type="hinge" axis="0 0 1" range="-3.14 3.14" damping="3"/>
        <geom type="capsule" fromto="0 0 0 0 0 0.08" size="0.032" material="arm_dark"/>
        <body name="{side}/upper_arm" pos="0 0 0.08">
          <joint name="{side}/shoulder" type="hinge" axis="0 1 0"
                 range="-1.85 1.25" damping="3"/>
          <geom type="capsule" fromto="0 0 0 {s18:.3f} 0 0.16"
                size="0.028" material="arm_white"/>
          <body name="{side}/forearm" pos="{s18:.3f} 0 0.16">
            <joint name="{side}/elbow" type="hinge" axis="0 1 0"
                   range="-1.76 1.60" damping="2.5"/>
            <geom type="capsule" fromto="0 0 0 {s16:.3f} 0 -0.04"
                  size="0.024" material="arm_white"/>
            <body name="{side}/wrist_roll" pos="{s16:.3f} 0 -0.04">
              <joint name="{side}/forearm_roll" type="hinge" axis="1 0 0"
                     range="-3.14 3.14" damping="1.5"/>
              <geom type="cylinder" size="0.018 0.018" material="arm_dark"/>
              <body name="{side}/wrist_angle_b" pos="{s04:.3f} 0 0">
                <joint name="{side}/wrist_angle" type="hinge" axis="0 1 0"
                       range="-1.86 2.23" damping="1.5"/>
                <geom type="sphere" size="0.018" material="arm_dark"/>
                <body name="{side}/gripper_base" pos="{s04:.3f} 0 -0.03">
                  <joint name="{side}/wrist_rotate" type="hinge" axis="1 0 0"
                         range="-3.14 3.14" damping="1"/>
                  <geom type="box" size="0.02 0.038 0.018" material="arm_accent"/>
                  <site name="{side}/gripper" pos="{s04:.3f} 0 -0.04"
                        size="0.01" rgba="0.22 0.74 0.97 0.7"/>
                  <camera name="wrist_cam_{side}" pos="{s01:.3f} 0 0.05"
                          xyaxes="0 {sign:.1f} 0 {-sign:.1f} 0 0.3" fovy="62"/>
                  <body name="{side}/finger" pos="{s03:.3f} 0.02 -0.035">
                    <joint name="{side}/finger_j" type="slide" axis="0 1 0"
                           range="0.002 0.037" damping="1"/>
                    <geom type="box" size="0.012 0.006 0.025" material="arm_dark"/>
                  </body>
                </body>
              </body>
            </body>
          </body>
        </body>
      </body>
    </body>"""


def _aloha_xml(profile: RobotProfile) -> str:
    left_arm = _aloha_arm_xml("left", -0.46, 1.0)
    right_arm = _aloha_arm_xml("right", 0.46, -1.0)
    return f"""<mujoco model="robocollect_aloha_bimanual">
  <option timestep="0.008" integrator="implicitfast" gravity="0 0 -9.81"/>
  {_STUDIO_ASSETS}
  <worldbody>
    <camera name="overhead_cam" pos="0 -0.78 0.72" xyaxes="1 0 0 0 0.68 0.73" fovy="46"/>
    {_common_props(profile)}
    {left_arm}
    {right_arm}
  </worldbody>
  <actuator>
    <position name="left/waist" joint="left/waist" kp="90" ctrlrange="-3.14 3.14"/>
    <position name="left/shoulder" joint="left/shoulder" kp="90" ctrlrange="-1.85 1.25"/>
    <position name="left/elbow" joint="left/elbow" kp="80" ctrlrange="-1.76 1.60"/>
    <position name="left/forearm_roll" joint="left/forearm_roll" kp="50" ctrlrange="-3.14 3.14"/>
    <position name="left/wrist_angle" joint="left/wrist_angle" kp="50" ctrlrange="-1.86 2.23"/>
    <position name="left/wrist_rotate" joint="left/wrist_rotate" kp="40" ctrlrange="-3.14 3.14"/>
    <position name="left/gripper" joint="left/finger_j" kp="60" ctrlrange="0.002 0.037"/>
    <position name="right/waist" joint="right/waist" kp="90" ctrlrange="-3.14 3.14"/>
    <position name="right/shoulder" joint="right/shoulder" kp="90" ctrlrange="-1.85 1.25"/>
    <position name="right/elbow" joint="right/elbow" kp="80" ctrlrange="-1.76 1.60"/>
    <position name="right/forearm_roll" joint="right/forearm_roll" kp="50" ctrlrange="-3.14 3.14"/>
    <position name="right/wrist_angle" joint="right/wrist_angle" kp="50" ctrlrange="-1.86 2.23"/>
    <position name="right/wrist_rotate" joint="right/wrist_rotate" kp="40" ctrlrange="-3.14 3.14"/>
    <position name="right/gripper" joint="right/finger_j" kp="60" ctrlrange="0.002 0.037"/>
  </actuator>
  <keyframe>
    <key name="neutral_pose"
         qpos="0 -0.2 0.35 0 0.2 0 0.025 0 0.2 -0.35 0 -0.2 0 0.025 -0.14 0.01 0.025 1 0 0 0"
         ctrl="0 -0.2 0.35 0 0.2 0 0.025 0 0.2 -0.35 0 -0.2 0 0.025"/>
  </keyframe>
</mujoco>"""


def build_procedural_xml(profile: RobotProfile) -> str:
    """Return offline-safe studio MJCF XML for the requested robot profile."""
    if profile.profile_id == "so_arm100":
        return _so100_xml(profile)
    if profile.profile_id == "aloha_bimanual":
        return _aloha_xml(profile)
    return _panda_xml(profile)
