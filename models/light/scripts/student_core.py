"""轻量模型共用的 CPU 推理环境。"""

import os
from functools import cache
from pathlib import Path

import numpy as np
import onnxruntime as ort

MODELS = Path(__file__).resolve().parents[1] / "model/student"
THREADS = int(os.environ.get("NAIWA_THREADS", "0")) or min(4, os.cpu_count() or 1)


@cache
def net(name):
    options = ort.SessionOptions()
    options.intra_op_num_threads = THREADS
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    options.enable_cpu_mem_arena = False
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(str(MODELS / f"{name}.onnx"), options, providers=["CPUExecutionProvider"])


def run(name, data):
    session = net(name)
    return session.run(None, {session.get_inputs()[0].name: data})


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -60, 60)))
