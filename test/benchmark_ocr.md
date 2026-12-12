# Accurate OCR benchmark findings

## Experimental methodology

The [benchmark](benchmark_ocr.py) ran Accurate at engine revision `b0383f82` on an NVIDIA GeForce RTX 2060 with the PP-OCRv6 medium detector and recognizer in Traditional Chinese mode (`chinese_cht`).

The [strategy comparison](ocr_profile.py) uses two controls. Exhaustive OCR (`exhaustive`) runs detection on every frame. Exact frame reuse (`published`) reuses the preceding OCR result when consecutive decoded frames are identical.

The recognition cache (`exact_recognition`) adds reuse when the ordered text crops match the previous recognition request. Batched detection (`batched`) disables frame reuse and processes the same frames as exhaustive OCR in temporal order, two per detector call.

Wall time includes predictor initialization. Timing comparisons exclude the first run and warm-ups and use the same clip and extraction mode for each strategy. Only end-to-end extraction enabled word segmentation.

## Performance

On a 301.5 s static AV1 clip, isolated extraction took 319.88 s with exhaustive OCR and 89.49 s with exact frame reuse (3.57× speedup). Frame reuse preserved all 134 cues and the classified frame observations. Adding the recognition cache took 90.03 s. Both reuse strategies decoded all 4,824 frames and made 1,074 detection calls and 871 recognition calls.

On a 4.5 s moving-background clip, batching processed all 72 frames in 36 detector calls. The table summarizes five end-to-end extractions per strategy after two warm-ups.

| Strategy | End-to-end median, 4.5 s clip | Measured range | Peak VRAM reserved by Paddle |
| --- | ---: | ---: | ---: |
| Exact frame reuse | 10.40 s | 9.98–10.85 s | 338 MiB |
| Exact frame reuse with recognition cache | 10.44 s | 10.35–10.55 s | 338 MiB |
| Batched detection | 10.21 s | 10.05–10.36 s | 552 MiB |

On a 63 s moving-background clip, isolated extraction took 69.02 s with exact frame reuse and 68.10 s with batching. With exact frame reuse, detection took 51.70 s, including 41.33 s in detector forward calls.

## Fidelity

The 13 [synthetic fixtures](ocr_corpus.py) contain 936 frames, including a variable-frame-rate sequence. Exhaustive OCR recovered all 30 expected cues with zero character errors and a maximum boundary error of 0.5 ms. The [frame comparison](ocr_fidelity.py) counts a frame as different if its classified text, coordinates or rejection reasons differ from exhaustive OCR. It counts confidence-only differences separately.

| Strategy | Frames sent to detector | Regions recognized | Different frames | Confidence-only differences |
| --- | ---: | ---: | ---: | ---: |
| Exhaustive | 936 | 687 | 0 | 0 |
| Exact frame reuse | 481 | 400 | 0 | 0 |
| Exact frame reuse with recognition cache | 481 | 390 | 0 | 0 |
| Batched detection | 936 | 687 | 0 | 0 |
| Expanded ROI | 936 | 687 | 560 | 0 |
| Expanded ROI with exact reuse | 377 | 386 | 560 | 0 |
| Structural change | 155 | 115 | 83 | 354 |

Cropping the detector input to the subtitle region of interest (ROI) plus a 24-pixel margin changed frame observations while preserving the synthetic SRTs. On a separate 135-frame bilingual clip, cropped detection produced 7 cues with or without exact ROI reuse. The two variants produced identical observations. Exhaustive OCR produced 17 cues. Exact frame reuse, frame reuse with a recognition cache and batched detection each matched exhaustive OCR on observations, confidence scores and cues.

The structural heuristic compared the ROI edge map with those of the preceding frame and the last frame processed by OCR. It reused results when at most 0.1% of pixels differed in each comparison. On the synthetic fade, it preserved the text but moved the start from 312 to 375 ms and the end from 4,250 to 4,500 ms.

## Limitations

The timing ranges overlap on the 4.5 s clip. The 63 s and 301.5 s clips each had one measured extraction per strategy. The benchmark did not evaluate batching combined with exact frame reuse.

The bilingual clip used exhaustive OCR as its reference, so agreement measures consistency with that output. Only the synthetic fixtures had independently specified text and timing.

## Conclusions

Keep exact frame reuse in Accurate. It reduced extraction time on the static clip with no observed loss of fidelity. On this device, the recognition cache gave no speedup on the 4.5 s and 301.5 s clips. The small timing gain from batching came with higher peak VRAM use.

Exclude expanded ROI detection and structural reuse from Accurate. Cropping changed the cue count on the bilingual clip, and structural reuse shifted subtitle boundaries even when the text matched.
