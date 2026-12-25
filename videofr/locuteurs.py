"""Diarisation approximative à la phrase. Les représentations ne quittent pas la mémoire."""

import wave

from videofr.poids import model_dir


def voice_encoder():
    """Un même extracteur local pour les groupes et la comparaison de deux prises."""
    import numpy as np
    import onnxruntime as ort
    import torch
    import torchaudio

    ort.disable_telemetry_events()
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 3
    engine = ort.InferenceSession(
        str(model_dir("locuteurs") / "resnet34.onnx"), opt, providers=["CPUExecutionProvider"]
    )

    def encode(samples):
        samples = np.asarray(samples, dtype="float32")
        if not len(samples):
            raise ValueError("Plage de parole hors audio")
        if len(samples) < 16000:
            samples = np.resize(samples, 16000)
        feat = torchaudio.compliance.kaldi.fbank(
            torch.from_numpy(samples[None]), num_mel_bins=80, sample_frequency=16000, dither=0
        )
        feat -= feat.mean(dim=0)
        vec = engine.run(None, {engine.get_inputs()[0].name: feat.numpy()[None]})[0].ravel()
        return vec / max(1e-8, np.linalg.norm(vec))

    return encode


def assign(rows, wav, count):
    import numpy as np
    from scipy.cluster.hierarchy import cut_tree, linkage

    if len(rows) < count:
        raise ValueError("Moins de segments que de locuteurs, diminuer --intervenants")
    encode = voice_encoder()
    vectors = []
    with wave.open(str(wav)) as f:
        for r in rows:
            length = min(8, r["end"] - r["start"])
            start = (r["start"] + r["end"] - length) / 2
            f.setpos(min(f.getnframes(), round(start * 16000)))
            samples = np.frombuffer(f.readframes(round(length * 16000)), dtype="<i2").astype(
                "float32"
            )
            vectors.append(encode(samples))
    x = np.array(vectors)
    # Borner le coût quadratique de la classification sur les très longs enregistrements.
    sample = x[np.linspace(0, len(x) - 1, min(len(x), 2000), dtype=int)]
    labels = cut_tree(linkage(sample, method="average", metric="cosine"), n_clusters=count).ravel()
    if len(x) > len(sample):
        centers = np.array([sample[labels == k].mean(axis=0) for k in range(count)])
        centers /= np.maximum(1e-8, np.linalg.norm(centers, axis=1, keepdims=True))
        labels = (x @ centers.T).argmax(axis=1)
    names = {}
    for r, label in zip(rows, labels):
        r["intervenant"] = names.setdefault(int(label), f"P{len(names) + 1}")
    print("Intervenants estimés par phrase, vérifier les identifiants dans traduction.json.")
