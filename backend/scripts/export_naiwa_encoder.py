"""把本机的 SigLIP 2 Base 224 视觉塔导出为独立的 ONNX 编码器，不联网下载模型。"""
import argparse
from importlib import import_module
from pathlib import Path


def export(snapshot: Path, output: Path):
    torch = import_module("torch")
    transformers = import_module("transformers")
    torch.set_num_threads(4)
    vision, info = transformers.SiglipVisionModel.from_pretrained(
        snapshot, local_files_only=True, use_safetensors=True, attn_implementation="eager",
        output_loading_info=True)
    if info.get("missing_keys") or info.get("mismatched_keys"):
        raise ValueError("视觉模型参数不完整")
    if vision.config.image_size != 224 or vision.config.hidden_size != 768:
        raise ValueError("需要 SigLIP 2 Base 224")

    class Encoder(torch.nn.Module):  # type: ignore[name-defined]  # 仅导出模型时加载 PyTorch。
        def __init__(self):
            super().__init__()
            self.vision = vision

        def forward(self, pixels):
            return self.vision(pixel_values=pixels).pooler_output

    model = Encoder().eval()
    torch.manual_seed(42)
    sample = torch.rand((1, 3, 224, 224)) * 2 - 1
    with torch.no_grad():
        torch.onnx.export(model, (sample,), str(output), dynamo=False, opset_version=18,
                          input_names=["pixels"], output_names=["embedding"],
                          dynamic_axes={"pixels": {0: "batch"}, "embedding": {0: "batch"}})
        ort = import_module("onnxruntime")
        session = ort.InferenceSession(str(output), providers=["CPUExecutionProvider"])
        for batch in [sample, torch.cat([sample, -sample])]:
            actual = session.run(None, {"pixels": batch.numpy()})[0]
            torch.testing.assert_close(torch.from_numpy(actual), model(batch), atol=1e-4, rtol=1e-4)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export(args.snapshot, args.output)
