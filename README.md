# Physical AI — Mobile Manipulator

**Simulation-only research and learning project | Physical AI 応用2 最終課題 | ID 83188**

車輪式移動ロボットとロボットハンドを統合した、画像AIによる3形状の認識・接近・把持・搬送・配置の開発成果です。MuJoCo上の物理シミュレーションで検証しました。実機には接続していません。

## Overview / 開発概要

- RGB camera images → red-object segmentation → 1,672-dimensional features → StandardScaler + RBF SVM.
- 3-class recognition: cube, cylinder, sphere. Confidence threshold: 0.80.
- AI selects the manipulation profile and authorizes approach motion only while the live prediction meets the gate.
- RGB-D distance estimation and deterministic wheel, arm, grip, contact and placement guards handle the actual motion and stopping decisions.
- Continuous grasp, lift, 30-second hold, reverse transport, placement and release with physics-based contact.

AIは形状判定と走行許可・制御プロファイル選択を担当し、走行停止や把持・配置の数値制御は距離、位置、接触力等の規則制御で実施します。

## Recorded simulation evidence / 検証結果

| Test | Recorded result |
|---|---:|
| Held-out synthetic image classification and confidence eligibility | 576/576 |
| Planned normal mission cases (OP010-C R2) | 30/30 |
| Specified controlled fault cases (OP011-C) | 7/7 |
| Final video mission cases (OP012) | 3/3 |

| Shape | Initial AI confidence | Minimum live confidence | Lift (mm) | Transport (m) | Final XY error (mm) |
|---|---:|---:|---:|---:|---:|
| Cube | 99.54% | 99.17% | 62.99 | 1.118 | 2.23 |
| Cylinder | 99.37% | 98.73% | 67.54 | 1.119 | 2.20 |
| Sphere | 99.49% | 98.09% | 67.17 | 1.119 | 0.98 |

Each metric refers to the specified recorded simulation cases only. The approved video is 146.4 seconds at 2× playback; the confidence overlay represents the recorded initial classification, not independently computed per-frame confidence. Video / 提出動画: [PAI最終課題_83188](https://youtu.be/-zgPquyG_zQ).

## Improvement / 工夫点

A previous model rejected approach motion after a sphere was incorrectly classified as a cube (52.23% confidence). The robot's simulated wheel commands were set to zero. OP010-B expanded the training conditions to account for viewpoint changes. The adopted fixed R2 model used 750 synthetic training images and 576 held-out images; no training/held-out feature overlap was recorded. The original diagnostic failure image was subsequently correctly classified as sphere with 99.12% confidence. No retraining occurred during the later normal, fault and video qualification runs.

## Files

- `code/pai_mm_op012.py`: exact recorded OP012 mission source; historical entry point, not standalone.
- `code/camera_feature_functions.py`: exact extracted RGB features from the earlier robot-hand project.
- `models/mm_threeclass_svm_r2.joblib`: exact fixed R2 model.
- `docs/`: historical development report (Japanese; Word and PDF).
- `results/Summary.json`: exact historical sanitized summary.
- `requirements.txt`: historical environment versions, not an installation guide.
- `THIRD_PARTY_NOTICES.md` and `third_party/`: upstream attribution and recorded Panda license.
- `SHA256SUMS.txt`: hashes of the files in this repository package except the manifest itself.

## Development sources / 開発・検証コード

The original final-mission source and the fixed R2 model remain unchanged. This submission supplements the archive with the following recorded development sources for inspection. They retain their original guards and Windows-project dependencies. The additional sources were syntax-checked; no new simulation or training run was performed.

| Source (under `code/history/`) | Recorded role |
|---|---|
| `pai_mm_op002c.py`, `pai_mm_op003.py` | Asset isolation and prior AI replay checks |
| `pai_mm_op004.py`, `pai_mm_op005.py` | Mobile Panda scene construction and simulation checks |
| `pai_mm_op006a.py`, `pai_mm_op007.py` | Initial image-model adaptation and physical grasp/lift |
| `pai_mm_op009.py`, `pai_mm_op009a.py`, `pai_mm_op009b.py`, `pai_mm_op009c.py` | Continuous shape-specific missions and common dispatch |
| `pai_mm_op010b.py` | R2 training, held-out evaluation and diagnostic regression |
| `pai_mm_op010c.py` | Fixed-R2 normal-case verification (30 cases) |
| `pai_mm_op011c.py` | Controlled fault tests (7 specified cases) |

`code/video_overlay_enhanced.py` is the recorded script used to annotate and combine the mission footage at 2× speed. Its original video and console-log inputs are not included. See `code/Source_Inventory.md` for provenance and hashes.

This is a source archive of the final mission and available supporting development stages, not every intermediate attempt; e.g. the separate OP008B historical source is not supplied. Original private logs, intermediate archives, training images and external robot assets are not included. Independent executable reproduction is not established; no protection checks have been removed to enable replay.

## Reproduction and safety / 再現性・安全上の注意

The verified environment was Windows, Python 3.13.2 and MuJoCo 3.14.0.
This is an archival reference, not a standalone executable release. The source depends on the original project directory, prior reports, archives, and upstream Panda XML/meshes, none of which are furnished as a complete replay environment. The historical report and results retain their original pre-publication status fields. Independent replay on a new computer has not been established.

Do not connect to or control a physical robot. This project is not a safety-certified controller. Obstacle avoidance, timeout and communication failures, sensor freshness, actual grip-force loss, unknown objects, multiple objects and real-world operation were not comprehensively qualified. Do not load untrusted joblib/pickle files; verify the model hash first.

## Attribution and rights

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). No third-party robot model or mesh files, raw training data, private run evidence, credentials or prior archives are included. No new open-source license for the project-authored code, trained model, or documents is granted by this package. The third-party license applies to the upstream material, not automatically to the entire project.

