"""RapidOCR in a child process: `python -m app.reading.rapid_ocr <png> <max_side>` prints JSON
{"text": ..., "confidence": ...}.

A child process, like Tesseract: the ONNX models take ~200 MB more while a page is read, and all of it
goes back to the system when the page is done, so the web process stays small between scans.
"""

import json
import sys


def read_png(path: str, max_side: int) -> dict:
    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR(
        max_side_len=max_side, det_limit_side_len=max_side, det_limit_type="max", use_cls=True,
        intra_op_num_threads=1, inter_op_num_threads=1, rec_batch_num=1,
    )
    result, _ = engine(path)
    if not result:
        return {"text": "", "confidence": 0.0}
    # Boxes come top to bottom; join boxes on the same line (centres within half a line height).
    boxes = sorted(
        ((sum(p[1] for p in box) / 4, box[0][0], abs(box[3][1] - box[0][1]), text, score) for box, text, score in result),
        key=lambda b: (b[0], b[1]),
    )
    lines: list[list[tuple]] = []
    for box in boxes:
        if lines and abs(lines[-1][0][0] - box[0]) < max(box[2], 1) / 2:
            lines[-1].append(box)
        else:
            lines.append([box])
    text = "\n".join("  ".join(b[3] for b in sorted(line, key=lambda b: b[1])) for line in lines)
    chars = sum(len(b[3]) for b in boxes) or 1
    confidence = sum(b[4] * len(b[3]) for b in boxes) / chars
    return {"text": text, "confidence": round(confidence, 4)}


if __name__ == "__main__":
    # ASCII-only JSON: the text can be Hindi, and a Windows console encoding (cp1252) can't print it,
    # which used to crash the child on the office PC. The parent's json.loads turns the escapes back.
    print(json.dumps(read_png(sys.argv[1], int(sys.argv[2]))))
