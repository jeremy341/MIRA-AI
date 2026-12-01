# MIRA machine speed benchmark

> Speed numbers are for this machine and say nothing about accuracy.

## Machine

| Field | Value |
|---|---|
| Platform | Windows-10-10.0.26300-SP0 |
| Python | 3.11.9 |
| CPU | AMD Ryzen 5 5600 6-Core Processor (6 physical, 12 logical) |
| Total RAM | 15.91 GiB |
| Raspberry Pi | no |
| ONNX Runtime providers | AzureExecutionProvider, CPUExecutionProvider |
| Versions | mira 1.1.0, onnxruntime 1.32.0, torch 2.13.0, ultralytics 8.4.129 |

## Models

| Model | Backend | Load ms | Mean ms | Median ms | P95 ms | Min ms | Max ms | FPS | Peak memory growth MB | Detections | Status |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| mira_exp019.pt | ultralytics | 4176.012 | 60.753 | 52.603 | 99.710 | 41.999 | 162.302 | 16.460 | 143.363 | 0 | OK |
| mira_exp019.onnx | onnx | 225.846 | 35.113 | 36.064 | 39.351 | 26.797 | 40.716 | 28.479 | 84.227 | 0 | OK |
