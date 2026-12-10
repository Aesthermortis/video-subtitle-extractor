from collections.abc import Mapping

import paddle


class HardwareAccelerator:

    def __init__(self, messages: Mapping[str, str], *, enabled: bool):
        self.__cuda = False
        self.__onnx_providers = []
        self.__enabled = enabled
        self.check_paddle()
        self.check_onnx(messages)

    def check_paddle(self):
        self.__cuda = paddle.is_compiled_with_cuda() and bool(paddle.static.cuda_places())

    def check_onnx(self, messages):
        if self.__cuda:
            return
        try:
            import onnxruntime as ort
            available_providers = ort.get_available_providers()
            for provider in available_providers:
                if provider in [
                    "CPUExecutionProvider"
                ]:
                    continue
                if provider not in [
                    "DmlExecutionProvider",         # DirectML，适用于 Windows GPU
                    "ROCMExecutionProvider",        # AMD ROCm
                    "MIGraphXExecutionProvider",    # AMD MIGraphX
                    "VitisAIExecutionProvider",     # AMD VitisAI，适用于 RyzenAI & Windows, 实测和DirectML性能似乎差不多
                    "OpenVINOExecutionProvider",    # Intel GPU
                    "MetalExecutionProvider",       # Apple macOS
                    "CoreMLExecutionProvider",      # Apple macOS
                    "CUDAExecutionProvider",        # Nvidia GPU
                ]:
                    print(messages['OnnxExectionProviderNotSupportedSkipped'].format(provider))
                    continue
                print(messages['OnnxExecutionProviderDetected'].format(provider))
                self.__onnx_providers.append(provider)
        except ModuleNotFoundError:
            print(messages['OnnxRuntimeNotInstall'])

    def has_accelerator(self):
        if not self.__enabled:
            return False
        return self.__cuda or len(self.__onnx_providers) > 0

    @property
    def accelerator_name(self):
        if not self.__enabled:
            return "CPU"
        if self.__cuda:
            return "GPU"
        elif len(self.__onnx_providers) > 0:
            return ", ".join(self.__onnx_providers)
        else:
            return "CPU"

    @property
    def onnx_providers(self):
        if not self.__enabled:
            return []
        return self.__onnx_providers

    @property
    def paddle_device(self):
        return "gpu:0" if self.has_cuda() else "cpu"

    def has_cuda(self):
        if not self.__enabled:
            return False
        return self.__cuda
