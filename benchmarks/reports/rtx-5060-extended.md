# RTX 5060 extended hybrid render

ShortsFlow rendered four five-second scenes on an RTX 5060 with 8,151 MiB of VRAM. FLUX.2 Klein generated four scene images. Two scenes used CPU camera motion, and two used LTX-Video Distilled on CUDA. All six workflows used a generation size of **832 × 480**. FFmpeg assembled them into a **1920 × 1080** delivery with Piper narration.

| Measurement | Observed value |
| --- | ---: |
| Final duration | 20.071 s |
| GPUFlow scheduler elapsed time | 145.422 s |
| Last sample since render start | 169.313 s |
| Sampled device VRAM peak | 7,543 MiB |
| Completed scheduler tasks | 16 |

The final file passed video, audio, narration, and duration checks. The delivery preset determines export dimensions, so the benchmark validates generation and delivery separately. The exact end-to-end time was unrecorded because the initial validator compared delivery dimensions with generation dimensions. The final file and native telemetry were used to verify the completed run after correcting that check. [Machine-readable result and GPU samples](./rtx-5060-extended.json)

The first attempt hit the configured free-RAM threshold. The completed attempt used a dedicated instance with `--lowvram --disable-pinned-memory --cache-none`, after stopping the other test services. This was one four-scene run. The 1080p delivery was assembled from the 480p generated assets. Longer timelines and higher native generation sizes need separate measurements.

## Reproduce

Set `STUDIO_COMFY_ROOT` and `STUDIO_COMFY_URL` to a dedicated ComfyUI instance with FLUX.2 Klein and LTX-Video installed. Install the Piper voice `en_US-lessac-medium` and make `ffmpeg`, `ffprobe` and `nvidia-smi` available on `PATH`.

```powershell
$env:STUDIO_COMFY_MANAGE_MEMORY = '1'
python -m benchmarks.run_real --output .\benchmarks\local-extended --profile extended --video-engine ltxv-distilled --policies resource_aware --repeats 1
```
