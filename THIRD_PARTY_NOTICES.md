# Third-party notices

## MuJoCo and MuJoCo Menagerie

- MuJoCo physics engine: https://github.com/google-deepmind/mujoco
- Franka Emika Panda simulation model: https://github.com/google-deepmind/mujoco_menagerie/tree/main/franka_emika_panda
- Upstream license for the Panda model: Apache License 2.0, https://www.apache.org/licenses/LICENSE-2.0
- The historical preparation report records revision `370c439` from the preceding robot-hand package; the local Git revision was not independently verified.
- The supplied Panda LICENSE file exactly matches the OP002/OP014 inventory SHA-256 and is preserved at `third_party/franka_emika_panda/LICENSE`.
- The Panda XML and meshes themselves are NOT redistributed. The video and report depict the Panda model in a custom mobile-manipulation simulation.

The simulation uses a mobile-base and task-scene integration with the Panda arm, including simulation-specific contact/solver settings. This is a derivative simulation configuration, not an official Franka or Google DeepMind product or endorsement.

## Earlier project and dependencies

The RGB feature extraction originates from the earlier three-shape robot-hand development. The original source SHA-256 is `ded91a3dfac0a3b08279d626f2d55e873540c5bc43e6eb8104f38a6983af5288`, matching the earlier verified public-code archive. The extracted source is unchanged from the OP013 candidate.

Dependencies are recorded in `requirements.txt`; their packages are not redistributed here and remain under their own upstream terms.

The Apache license copy is included for attribution of the Panda model; it is not a license grant for the project-authored material. The author must possess permission to publish that material, including the trained model and rendered video.

