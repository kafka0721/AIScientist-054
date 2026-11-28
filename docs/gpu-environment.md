# 本机 GPU 实验环境

本机使用 NVIDIA GeForce RTX 4050 Laptop GPU（6 GB 显存），保留原有 NVIDIA 581.86 驱动。

## 环境位置

- Python：`E:\AIScientist\.venv\Scripts\python.exe`（Python 3.12）
- CUDA 12.8.1 计算库与编译器：`E:\AIScientist\.local-home\cuda\v12.8`
- 安装来源：NVIDIA 官方 CUDA redistributable archives、PyTorch 官方 CUDA 12.8 wheels、PyPI CuPy wheels。
- CUDA 组件安装清单：`.local-home/cuda/v12.8/installed-components.json`；下载归档按官方 SHA256 校验。
- Python 包版本与实际 GPU 验证结果：`artifacts/gpu-environment-check.json`。

## 从工作区运行实验

在 PowerShell 中先激活项目 GPU 环境：

```powershell
. E:\AIScientist\scripts\activate-gpu.ps1
Set-Location E:\data
python your_experiment.py
```

项目生产启动脚本会自动加载上述环境。已经运行的服务需要重新启动，才能继承新的 CUDA/Python 路径。不要在实验中误用系统的其他 Python 环境。

复验 GPU：

```powershell
. E:\AIScientist\scripts\activate-gpu.ps1
python E:\AIScientist\scripts\check-gpu-environment.py
```

验证覆盖 PyTorch GPU/CPU 矩阵计算比对、CNN 前向/反向与参数更新、torchvision CUDA NMS、CuPy 矩阵计算/FFT/线性求解/NVRTC 内核编译。

## 使用边界

- 新版 TensorFlow 的 CUDA 加速需要 WSL2/Linux，未安装到当前原生 Windows 环境。
- 此处采用 NVIDIA 官方组件归档，包含 nvcc、CUDA 头文件与运行/计算库；没有安装 Nsight 图形分析工具或 Visual Studio 集成。
- 编译自定义 CUDA/C++ 扩展还需要兼容的 Microsoft Visual C++ Build Tools；预编译 PyTorch 运算与 CuPy NVRTC 运算不需要它。
- 6 GB 显存同时承担桌面显示，训练从较小 batch size 开始，根据实际峰值调整。
- 科研过程记录到 `E:\data\development`；环境约束和关键结论记录到 `E:\data\memory`。
- GPU 包单独安装到当前虚拟环境，没有改写项目的通用依赖锁文件。重建环境或执行会删除额外依赖的同步操作后，需重新安装 GPU 包。
