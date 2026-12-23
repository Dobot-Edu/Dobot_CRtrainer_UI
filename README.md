# CRtrainer Single-Arm Workbench

[中文](README.zh.md) | [English](README.md)

![Ubuntu](https://img.shields.io/badge/OS-Ubuntu-E95420?logo=ubuntu&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11%20%2F%203.12-3776AB?logo=python&logoColor=white)
![Node.js](https://img.shields.io/badge/Node.js-22.12%2B-43853D?logo=nodedotjs&logoColor=white)
![LeRobot](https://img.shields.io/badge/LeRobot-v3-F9C642)
![Dobot CR5A](https://img.shields.io/badge/Dobot-CR5A-0054C6)
![RealSense](https://img.shields.io/badge/RealSense-Top%20%2B%20Wrist-0877F9)
![ACT and Pi0.5](https://img.shields.io/badge/Policy-ACT%20%2F%20Pi0.5-6953B8)

Teleoperate a Dobot CR5A with a Dynamixel leader and record demonstrations with top and wrist cameras. The workbench converts recordings to LeRobot v3 and supports ACT and π0.5 training and inference.

For VR teleoperation, see [Dobot-Edu/Dobot_CRtrainer](https://github.com/Dobot-Edu/Dobot_CRtrainer).

![Single-arm collection, conversion, training and inference](operator_ui/public/assets/workflow-crtrainer.png)

| Policy | Local training | Training over SSH | Local inference |
| --- | --- | --- | --- |
| ACT | Yes | Yes | Yes |
| π0.5 | Disabled | Requires pretrained weights | Supports RTC and language prompts |

## Deployment

### 1. Prepare the system

We recommend Ubuntu 24.04 LTS. Install Git, Python 3.10+, Conda and an NVIDIA driver compatible with [PyTorch](requirements.txt).

### 2. Install dependencies

The frontend requires Node.js 22.12+ and npm. With [nvm](https://github.com/nvm-sh/nvm), run the following commands.

```bash
nvm install 22
nvm use 22
```

Install both Conda environments from the project root. Set `CONDA_ROOT` first if Conda is outside `$HOME/miniforge3`.

```bash
bash install_env/install_dobot_crtrainer.sh
bash install_env/install_dobot_lerobot.sh
```

### 3. Start the workbench

```bash
bash operator_ui/start_ui.sh
```

Open the [local workbench](http://127.0.0.1:4173/). Under 工作台设置 select `dobot-crtrainer` for collection and `dobot-lerobot` for conversion, training and inference.

### 4. Connect the devices

Check the robot IP, leader calibration, workspace and initial pose in [teleop.ini](dobot_config/teleop.ini) against your hardware. Enter the top and wrist camera serials in 工作台设置.

The workbench updates this tracked file and keeps backups in `outputs/config_backups/`. Review site-specific settings before committing.

## Using the workbench

### 1. Data collection

![Set up the leader, choose the dataset directory, preview two cameras and start collection](operator_ui/docs/platform-usage/collection-en.png)

1. Click 串口识别 to detect the port. For a new leader, test its buttons in 主手调试. Follow the [calibration guide](data_collection/WORKFLOW.md), lock the leader, open the gripper and save offsets under 主手标定.
2. Choose the parent directory and enter the dataset name separately. Recording runs at 30 Hz. The task prompt is optional. Episodes go to `<parent>/<dataset>/episodes/`.
3. Click 启动预览 to check both views. Clear the workspace, then click 开始采集 and confirm to connect and enable the arm.
4. Hold A to begin alignment or stop following. Once aligned, tap A to toggle the leader lock. Tap B to start or finish an episode. Click 停止采集 to end the session.

![Inspect a saved episode and locate the trash button](operator_ui/docs/platform-usage/collection-records-en.png)

Check the episode ID in 采集记录 before clicking the trash icon to move the saved episode to the system trash.

### 2. Dataset conversion

![Choose the raw episodes, destination, frame rate and prompt, then track conversion](operator_ui/docs/platform-usage/conversion-en.png)

1. Select `episodes/` as the source, choose a new output directory and match the recording rate.
2. Select 单任务 and enter a prompt, or choose 质检分段 for inspection tasks. Click 开始转换 and follow progress on the right.

### 3. Model training

**Local ACT training**

![Choose ACT, a local dataset, a new experiment directory and the training parameters](operator_ui/docs/platform-usage/training-en.png)

1. Select ACT and 本地训练. Choose the converted LeRobot dataset, name the experiment and set its output directory.
2. Set the batch size, steps and chunk size. Click 启动训练 and track progress and loss under 训练监控.

**Remote ACT and π0.5 training**

![Set up SSH, choose remote paths, transfer the dataset and download weights](operator_ui/docs/platform-usage/training-remote-en.png)

1. Set up the project and `dobot-lerobot` on the server. Enter SSH details, select the remote Python executable and project root, then click 测试连接.
2. Upload or select the dataset and set the run name and output directory. π0.5 requires remote training and a base model directory.
3. Click 启动训练. Once training finishes, click 下载权重 and choose the checkpoint’s `pretrained_model/` and a local parent directory.

### 4. Model inference

![Check the camera views, policy, weights, start pose and readiness for inference](operator_ui/docs/platform-usage/inference-en.png)

1. Preview both cameras. Select ACT or π0.5 and the matching `pretrained_model/` directory. For π0.5, match the training prompt mode.
2. To start from the dataset pose, link or select `doc/state_center.json` and preview the pose. Click 运行前检查. Once the checks pass and the path is clear, click 启动推理.

![Return to the calibration pose or inspect and replay a single raw episode](operator_ui/docs/platform-usage/robot-tools-en.png)

Reset (重置机械臂) requires an enabled arm. It initializes the gripper and returns to the calibration pose. To replay, select one `episode_*` folder and click 读取轨迹. Align the arm with the first frame and clear the path before clicking 开始复现. The gripper stays unchanged.

The workbench remembers forms except SSH passwords. Use 清空记忆 in 工作台设置 to clear them. See the [workbench guide](operator_ui/README.md).

## Using scripts

Run commands from the project root. Replace each bracketed placeholder, including its angle brackets. Stop web tasks and camera previews before accessing hardware.

### 1. Data collection

**Detect the serial port**

```bash
conda activate dobot-crtrainer
python data_collection/1_find_port.py
```

**Test the leader**

```bash
python data_collection/3_just_buttonA.py
```

Tap A to unlock, set the calibration pose, open the gripper fully and tap A again to lock. Press `Ctrl+C` to exit with the leader locked.

**Calibrate the leader**

```bash
python data_collection/2_get_offset.py
```

The command reads joint angles by default. To recalibrate, lock the leader in the [reference pose](data_collection/WORKFLOW.md) and add `--calibrate --confirm` to save.

**Check the robot**

```bash
python data_collection/launch_nodes.py --skip-pose-init
```

The [initialization script](data_collection/launch_nodes.py) only reads status with `--skip-pose-init`. Omitting this flag enables and moves the robot and tests the enabled gripper.

**Start collection**

![Collection defaults for dry run, execution, robot enable and task name](operator_ui/docs/code-usage/run-control.png)

Set `--task` in the [collection command](data_collection/run_control.py#L21-L36) and check leader input first.

```bash
python data_collection/run_control.py --dry-run --no-gripper --task "<TASK>"
```

**Removing `--dry-run --no-gripper` enables live arm and gripper control with a default speed factor of 100%.** Verify poses, limits and clearance first. A and B work as in the web interface.

### 2. Dataset conversion

![Conversion defaults for paths, task labels and frame rate](operator_ui/docs/code-usage/convert-dataset.png)

Pass the parent directory as `--dataset-dir` and the task name as `--task` to the [converter](data_collection/convert_to_lerobot.py#L42-L104). Use a fixed prompt for a single task.

```bash
conda activate dobot-lerobot
python data_collection/convert_to_lerobot.py \
  --dataset-dir "<DATA>" --task "<TASK>" --output-dir "<OUT>" \
  --repo-id "local/<DATASET>" --use-videos \
  --no-cosmetics-stage-labels --task-prompt "<PROMPT>"
```

### 3. Model training

**ACT training**

![ACT options for datasets, experiment names, steps, logging and checkpoints](operator_ui/docs/code-usage/train-act.png)

Run the [ACT trainer](ModelTrain/train_act.py#L294-L298) in `dobot-lerobot` with the converted dataset and a fresh output directory.

```bash
python ModelTrain/train_act.py --dataset-root "<ROOT>" --output-dir "<OUT>"
```

**π0.5 training**

![π0.5 entry point, SSH session check and base model override](operator_ui/docs/code-usage/train-pi05.png)

Connect to the server over SSH, activate `dobot-lerobot` and run the [π0.5 trainer](ModelTrain/train_pi0.5.py#L2-L5) with server paths.

```bash
python ModelTrain/train_pi0.5.py --dataset-root "<ROOT>" \
  --output-dir "<OUT>" --pretrained-path "<BASE>"
```

### 4. Model inference

Activate `dobot-lerobot` on the workstation. Both policies run locally and require an explicit `--execute` to request physical motion.

**ACT inference**

![ACT arguments for checkpoint, device, start pose, execution and model checks](operator_ui/docs/code-usage/inference-act.png)

Use `--check-only` to test model loading with the [ACT script](Run_Inference/run_inference_act.py#L20-L27). Remove it to run inference.

```bash
python Run_Inference/run_inference_act.py --checkpoint "<WEIGHTS>" --check-only
```

**π0.5 inference**

![π0.5 task mode, prompt, start pose, RTC and execution options](operator_ui/docs/code-usage/inference-pi05.png)

Check `TASK_MODE`, `TASK_PROMPT` and the [start pose](Run_Inference/run_inference_pi05.py#L125-L127) in the [π0.5 script](Run_Inference/run_inference_pi05.py#L64-L74). Use `fixed` for a single task.

```bash
python Run_Inference/run_inference_pi05.py --checkpoint "<WEIGHTS>"
```

### 5. Robot reset and trajectory replay

**Return to the collection start pose**

```bash
conda activate dobot-crtrainer
python scripts/restore_initial_pose.py --dry-run
```

The [reset script](scripts/restore_initial_pose.py) reads poses by default. Verify robot enable, target pose, speed and clearance before replacing `--dry-run` with `--execute`.

**Replay a recorded episode**

![Replay prints the frame count and starting joint angles before checking for execution](operator_ui/docs/code-usage/replay-trajectory.png)

```bash
python scripts/replay_trajectory.py "<EPISODE>"
```

The [replay script](scripts/replay_trajectory.py#L99-L107) prints the frame count and initial joint angles. Align the arm and clear the path before adding `--execute`.

## Tests and licensing

```bash
conda activate dobot-crtrainer
python -B -m unittest discover -s tests
npm ci --prefix operator_ui
npm test --prefix operator_ui
npm run build --prefix operator_ui
```

The project uses the [MIT license](LICENSE). The interface adapts [Dobot Xtrainer](https://github.com/Dobot-Edu/dobot_xtrainer) under the [UI license](operator_ui/LICENSE). The bundled [LeRobot source](ModelTrain/lerobot-main/) retains its [Apache 2.0 license](ModelTrain/lerobot-main/LICENSE).
