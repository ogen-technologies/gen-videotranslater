"""Les moteurs ne cohabitent jamais sur le GPU. Clients hors ligne uniquement."""

import itertools
import json
import os
import sys
import time
import wave
from pathlib import Path

from videofr.atelier import LANG, THREADS, read, save, timing
from videofr.poids import model_dir

for name in ("HF_HUB_OFFLINE", "HF_HUB_DISABLE_TELEMETRY", "TRANSFORMERS_OFFLINE"):
    os.environ[name] = "1"
os.environ.setdefault("OMP_NUM_THREADS", str(THREADS))
os.environ["TOKENIZERS_PARALLELISM"] = "false"


def transcribe(folder, device, model, language, vad, block, ranges=()):
    started = time.perf_counter()
    import numpy as np
    import onnxruntime

    onnxruntime.disable_telemetry_events()
    from faster_whisper import WhisperModel

    engine = WhisperModel(
        str(model_dir(model)),
        device=device,
        cpu_threads=THREADS,
        compute_type="int8_float16" if device == "cuda" else "int8",
        local_files_only=True,
    )
    timing(folder, "chargement_asr", started, device=device, modele=model)
    started = time.perf_counter()
    parts = folder / "blocs"
    parts.mkdir(exist_ok=True)
    lang = None if language == "auto" else language
    with wave.open(str(folder / "audio.wav")) as wav:
        rate = wav.getframerate()
        length = wav.getnframes() / rate
        borders = sorted({0, length, *(t for a, b, _ in ranges for t in (a, b) if 0 < t < length)})
        jobs = []
        for lo, hi in itertools.pairwise(borders):
            fixed = next((code for a, b, code in ranges if a <= lo < b), None)
            for offset in range(lo, int(hi + 0.99999), block):
                jobs.append((lo, hi, fixed, offset))
        for lo, hi, fixed, offset in jobs:
            path = parts / f"{offset:08d}.json"
            if path.exists():
                if not fixed:
                    lang = read(path)["lang"] or lang
                continue
            left, right = max(lo, offset - 6), min(hi, offset + block + 6)
            wav.setpos(left * rate)
            pcm = np.frombuffer(wav.readframes(round((right - left) * rate)), dtype="<i2")
            audio = pcm.astype(np.float32) / 32768
            words = []
            if np.max(np.abs(audio), initial=0) > 0.0001:
                segments, info = engine.transcribe(
                    audio,
                    language=fixed or lang,
                    task="transcribe",
                    beam_size=3,
                    word_timestamps=True,
                    condition_on_previous_text=False,
                    vad_filter=vad,
                    vad_parameters={"min_silence_duration_ms": 650, "speech_pad_ms": 350}
                    if vad
                    else None,
                )
                for s in segments:
                    if not s.words and s.text.strip():
                        raise ValueError(f"Horodatage absent vers {s.start + left:.2f} s")
                    for w in s.words or ():
                        if not w.word.strip():
                            continue
                        start = max(left, min(right, left + w.start))
                        end = min(right, max(start, left + w.end))
                        words.append(
                            {
                                "start": round(start, 3),
                                "end": round(end, 3),
                                "text": w.word,
                                "proba": round(w.probability, 3),
                            }
                        )
                if words and not fixed and lang is None:
                    if info.language not in LANG:
                        raise ValueError(f"Langue détectée {info.language}, préciser --lang")
                    lang = info.language
                    print("Langue détectée", lang, flush=True)
            save(
                path,
                {
                    "lang": fixed or lang,
                    "device": device,
                    "debut": offset,
                    "fin": min(hi, offset + block),
                    "mots": words,
                },
            )
            print(f"Transcrit {min(hi, offset + block):.1f} / {length:.1f} s", flush=True)
    timing(folder, "asr", started, device=device)


def load_translation(backend):
    from transformers import AutoTokenizer

    root = model_dir("nllb", tokenizer_only=backend == "ct2")
    tok = AutoTokenizer.from_pretrained(root, local_files_only=True, src_lang="deu_Latn")
    if backend == "ct2":
        import ctranslate2

        engine = ctranslate2.Translator(
            str(model_dir("nllb-int8")), device="cpu", compute_type="int8", intra_threads=THREADS
        )
    else:
        import torch
        from transformers import AutoModelForSeq2SeqLM

        torch.set_num_threads(THREADS)
        engine = AutoModelForSeq2SeqLM.from_pretrained(
            root, local_files_only=True, dtype=torch.float32
        ).eval()

    def batch(texts, lang):
        tok.src_lang = LANG[lang]
        encoded = tok(texts, padding=True, return_tensors="pt")
        if encoded.input_ids.shape[1] > 512:
            raise ValueError("Plus de 512 jetons, subdiviser la phrase dans traduction.json")
        if backend == "ct2":
            inputs = [
                tok.convert_ids_to_tokens([i for i in ids if i != tok.pad_token_id])
                for ids in encoded.input_ids.tolist()
            ]
            out = engine.translate_batch(
                inputs,
                target_prefix=[["fra_Latn"] for _ in texts],
                beam_size=2,
                max_decoding_length=384,
                max_input_length=512,
            )
            hyps = [r.hypotheses[0] for r in out]
            for i, hypothesis in enumerate(hyps):
                if not hypothesis or len(hypothesis) >= 383 or hypothesis[0] != "fra_Latn":
                    print(
                        "Boucle de traduction détectée. Nouvelle tentative sans répétitions.",
                        flush=True,
                    )
                    retry = engine.translate_batch(
                        [inputs[i]],
                        target_prefix=[["fra_Latn"]],
                        beam_size=4,
                        max_decoding_length=384,
                        no_repeat_ngram_size=4,
                    )
                    hyps[i] = retry[0].hypotheses[0]
                    if not hyps[i] or len(hyps[i]) >= 383 or hyps[i][0] != "fra_Latn":
                        raise ValueError("Fin de traduction incertaine, subdiviser la phrase")
            ids = [tok.convert_tokens_to_ids(h) for h in hyps]
        else:
            with torch.inference_mode():
                ids = engine.generate(
                    **encoded,
                    forced_bos_token_id=tok.convert_tokens_to_ids("fra_Latn"),
                    num_beams=2,
                    max_new_tokens=384,
                )
            if ids.shape[1] >= 385:
                raise ValueError("Traduction trop longue, subdiviser la phrase")
        return [s.strip() for s in tok.batch_decode(ids, skip_special_tokens=True)]

    return batch


def translate(folder, backend, name="traduction"):
    from videofr.atelier import digest

    target = folder / (name + ".json")
    before = digest(target)
    rows = read(target)
    pending = [i for i, r in enumerate(rows) if not r["fr"].strip()]
    if not pending:
        return
    start = time.perf_counter()
    batch = load_translation(backend)
    timing(folder, "chargement_" + backend, start)
    start = time.perf_counter()
    done = 0
    for lang in LANG:
        group = [i for i in pending if rows[i]["lang"] == lang]
        group.sort(key=lambda i: len(rows[i]["src"]))
        for pos in range(0, len(group), 8):
            ix = group[pos : pos + 8]
            answers = batch([rows[i]["src"] for i in ix], lang)
            for i, text in zip(ix, answers, strict=True):
                if not text:
                    raise ValueError(f"Traduction vide au segment {i + 1}")
                rows[i]["fr"] = text
            if digest(target) != before:
                raise ValueError(f"{target} modifié pendant le traitement, relancer")
            save(target, rows)
            before = digest(target)
            done += len(ix)
            print(f"Traduits {done} / {len(pending)}", flush=True)
    timing(folder, "traduction_" + backend, start, phrases=done)


if __name__ == "__main__":
    command, folder, *args = sys.argv[1:]
    if command == "asr":
        model, language, vad, block, ranges, device = args
        transcribe(
            Path(folder), device, model, language, vad == "1", int(block), json.loads(ranges)
        )
    elif command == "mt":
        translate(Path(folder), *args)
