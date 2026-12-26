import unittest
from eidrum.generation_guard import guarded_factual_stream,repeated_suffix

def chunks(items,reason="stop",closed=None):
    try:
        for item in items:
            yield {"message":{"content":item},"done":False}
        yield {"message":{"content":""},"done":True,"done_reason":reason}
    finally:
        if closed is not None:closed.append(True)

class GenerationGuardTests(unittest.TestCase):
    def test_exact_cycle_detected_and_model_stream_closed(self):
        closed=[];trace={}
        frames=list(guarded_factual_stream(chunks(["Ответ",": "]*100,closed=closed),trace))
        self.assertEqual(trace,{"status":"repetition"})
        self.assertEqual("".join(x["message"]["content"] for x in frames),"")
        self.assertEqual(frames[-1]["done_reason"],"eidrum_repetition")
        self.assertEqual(closed,[True])

    def test_normal_text_passes_unchanged(self):
        items=["Оттава"," — столица Канады."]+[" Разные предложения о фактах "+str(i)+"." for i in range(30)]
        trace={}
        frames=list(guarded_factual_stream(chunks(items),trace))
        self.assertEqual("".join(x["message"]["content"] for x in frames),"".join(items))
        self.assertEqual(trace,{})
        self.assertFalse(repeated_suffix("очень очень очень важно"))

    def test_long_answer_streams_then_stops(self):
        prefix="".join("Уникальная строка "+str(i)+". " for i in range(40))
        trace={}
        gen=guarded_factual_stream(chunks([prefix]+["Ответ: "]*80),trace)
        first=next(gen)
        self.assertEqual(first["message"]["content"],prefix[:-240])
        rest=list(gen)
        self.assertEqual(trace["status"],"repetition")
        self.assertNotIn("Ответ:","".join(x["message"]["content"] for x in rest))

    def test_length_not_mislabeled_as_complete(self):
        trace={}
        frames=list(guarded_factual_stream(chunks(["Неполный ответ"],"length"),trace))
        self.assertEqual(trace["status"],"truncated")
        self.assertEqual(frames[0]["message"]["content"],"Неполный ответ")
