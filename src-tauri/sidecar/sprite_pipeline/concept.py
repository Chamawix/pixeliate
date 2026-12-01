"""Stage 1: concept generation.

Thin adapter over the sidecar's already-loaded SD pipeline — the sprite
pipeline never loads its own copy of the model (6GB VRAM: one model at
a time). When used standalone (CLI validation), ConceptGenerator loads
All-In-One-Pixel-Model itself, fp32 on CUDA (Turing cards produce NaN
in fp16 — see memory: fp16 NaN issue).
"""
import numpy as np


PROMPT_SUFFIX = ", full body, single character, standing pose, {bg}, in pixelsprite style"


def build_prompt(description: str, cfg) -> str:
    """V8 prompt template (verbatim from the validated run)."""
    return f"{description}{PROMPT_SUFFIX.format(bg=cfg.bg_style)}"


class ConceptGenerator:
    """Wraps a diffusers StableDiffusionPipeline for concept generation."""

    def __init__(self, pipeline=None, device="cuda"):
        self.pipeline = pipeline
        self.device = device

    @classmethod
    def standalone(cls, model_path: str, device: str = "cuda"):
        import torch
        from diffusers import StableDiffusionPipeline
        pipe = StableDiffusionPipeline.from_pretrained(
            model_path, torch_dtype=torch.float32,
            safety_checker=None, requires_safety_checker=False)
        pipe = pipe.to(device)
        pipe.set_progress_bar_config(disable=True)
        return cls(pipe, device)

    def generate(self, prompt: str, negative: str, seed: int, cfg,
                 progress_callback=None):
        """Returns (PIL.Image 512x512 RGB, effective_seed)."""
        import torch
        if seed is None or int(seed) == -1:
            seed = int(np.random.randint(0, 2**31))
        gen = torch.Generator(device=self.device).manual_seed(int(seed))
        cb = None
        if progress_callback:
            def cb(pipeline, step_index, timestep, callback_kwargs):
                progress_callback(int(step_index) + 1, cfg.steps)
                return callback_kwargs
        out = self.pipeline(
            prompt=prompt, negative_prompt=negative,
            width=cfg.concept_size, height=cfg.concept_size,
            num_inference_steps=cfg.steps,
            guidance_scale=float(cfg.guidance),
            generator=gen, callback_on_step_end=cb)
        return out.images[0], int(seed)
