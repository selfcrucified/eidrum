"""Bounded repetition guard for direct factual generation.

This detects literal cycles, not wrong facts or legitimate semantic repetition.
It never invents an answer or retries a model invisibly. A short holdback keeps
a label-only loop out of the visible transcript; longer answers still stream.
"""
from collections import deque
import re

TOKEN = re.compile(r"\w+|[^\w\s]", re.UNICODE)
SCAN = 2048
HOLD = 240
MAX_PERIOD = 12
REPEATS = 6


def repeated_suffix(text):
    tokens=TOKEN.findall(text[-SCAN:])
    # Require six exact consecutive copies of a bounded token phrase and
    # substantial text. Ignore short stutters, normal enumerations, etc.
    for width in range(1,min(MAX_PERIOD,len(tokens)//REPEATS)+1):
        block=tokens[-width:]
        if sum(map(len,block))*REPEATS<30:
            continue
        if all(tokens[-width*k:-width*(k-1)]==block
               for k in range(2,REPEATS+1)):
            return True
    return False


def guarded_factual_stream(stream,trace):
    pending=deque()
    size=0
    history=""
    try:
        for chunk in stream:
            msg=chunk.get("message",{})
            content=msg.get("content","")
            if not isinstance(content,str):
                raise TypeError("Invalid model content")
            history=(history+content)[-SCAN:]
            if repeated_suffix(history):
                trace["status"]="repetition"
                # Do not publish the retained tail, nor advertise a successful
                # finish. Already streamed useful text is explicitly partial.
                yield {"message":{"content":""},"done":True,"done_reason":"eidrum_repetition"}
                return
            if msg.get("tool_calls") or msg.get("thinking"):
                yield from pending
                pending.clear();size=0
                yield chunk
                if chunk.get("done"):
                    return
                continue
            if not chunk.get("done") and len(content)>HOLD:
                yield from pending
                pending.clear();size=0
                yield {**chunk,"message":{**msg,"content":content[:-HOLD]}}
                content=content[-HOLD:]
                chunk={**chunk,"message":{**msg,"content":content}}
            pending.append(chunk);size+=len(content)
            if chunk.get("done"):
                if chunk.get("done_reason")=="length":
                    trace["status"]="truncated"
                yield from pending
                return
            # Keep at most HOLD characters plus one provider chunk. Empty
            # frames cannot grow the queue indefinitely.
            while pending and (size-len(pending[0].get("message",{}).get("content",""))>=HOLD or len(pending)>256):
                first=pending.popleft()
                size-=len(first.get("message",{}).get("content",""))
                yield first
        yield from pending
    finally:
        stream.close()
