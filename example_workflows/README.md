# Powder Nodes workflows

Each FULL workflow includes manual prompts, Image to Prompt, optional enhancement, Canvas and the task modes supported by its model. Open the **Models** subgraph to adjust advanced loader settings; select installed model files on its exposed controls. Model weights are not included.

Choose **MINIMAL / SIMPLE / HIGH DETAILS / SUPER DETAILS** with **detail** beside seed in the main Enhancer group. This controls the existing master selector; editing the master text remains inside the subgraph. **Original / Enhanced** still determines whether enhancement runs.

| Model / variant | Workflow |
| --- | --- |
| BOOGU Base | [BOOGU Base](E2GO_Boogu_Base_FULL.json) |
| BOOGU Turbo | [BOOGU Turbo](E2GO_Boogu_Turbo_FULL.json) |
| BOOGU Edit | [BOOGU Edit](E2GO_Boogu_Edit_FULL.json) |
| BOOGU Edit Turbo | [BOOGU Edit Turbo](E2GO_Boogu_Edit_Turbo_FULL.json) |
| FLUX.2 Klein | [FLUX.2 Klein](E2GO_Flux2_Klein_FULL.json) |
| FLUX.3 Klein Base | [FLUX.3 Klein Base](E2GO_Flux3_Klein_Base_FULL.json) |
| FLUX.3 Klein Distilled | [FLUX.3 Klein Distilled](E2GO_Flux3_Klein_Distilled_FULL.json) |
| Ideogram 4 | [Ideogram 4](E2GO_Ideogram4_FULL_EXPERIMENTAL.json) |
| Ideogram 4.6 — Magic Prompt | [Ideogram 4.6 Magic Prompt](E2GO_Ideogram46_FULL.json) |
| Ideogram 4.6 — text enhancement without Magic LoRA | [Ideogram 4.6 Text](E2GO_Ideogram46_NO_LORA_FULL.json) |
| Krea 2 Turbo | [Krea 2 Turbo](E2GO_Krea2_Turbo_FULL.json) |
| MOSS SFT | [MOSS SFT](E2GO_MOSS_SFT_FULL.json) |
| MOSS SFT Turbo - 4 steps - Generate only | [MOSS SFT Turbo](E2GO_MOSS_SFT_Turbo_FULL.json) |
| Qwen Image 2.1 | [Qwen Image 2.1](E2GO_Qwen21_FULL.json) |
| Qwen Image 2512 / Edit 2511 | [Qwen 2512 / Edit 2511](E2GO_Qwen_2512_2511_FULL.json) |
| SDXL | [SDXL](E2GO_SDXL_FULL.json) |
| Z-Image Base | [Z-Image Base](E2GO_ZImage_Base_FULL.json) |
| Z-Image Turbo | [Z-Image Turbo](E2GO_ZImage_Turbo_FULL.json) |

**Ideogram 4 and 4.6 are separate choices.** Ideogram 4 keeps its dual-model recipe and experimental first-sigma option. Ideogram 4.6 uses one model, CFG 1 and its own schedule. Do not swap their weights without changing the recipe. Both remain available.

**Manual text:** select My text, then Original to use it directly or Enhanced to improve it.

**Image to Prompt:** upload a reference in group 3A, select From image, and choose As in image, Creative details or Creative reinterpretation, each Compact / Extended. Original uses the selected description directly; Enhanced runs it through group 3B. The existing prompt encoder serves both stages. The former separate Krea 2 Image to Prompt prototype is now part of the main Krea 2 workflow.

The description reference does not replace the Canvas source. For editing, load the image to edit in Canvas and choose a supported task. Advanced master instructions, temperature and other settings remain inside the subgraphs. Enable All six variants with Ctrl+M only when you want that additional preview.

Generated images are saved under a date folder, with the date, workflow model/variant and a sequential counter in the filename. Grid Saver is optional and keeps its own output settings.

See the [main guide](../README.md) / [русское руководство](../README.ru.md) for model requirements and node behavior.
