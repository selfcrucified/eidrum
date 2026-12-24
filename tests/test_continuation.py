import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eidrum.continuation import TASK_CHARS, task_checkpoints, resume_snapshot, exact_checkpoint_code, RESUME_CHARS, RESUME_HEADING, RESUME_SCAN
from eidrum.episodes import episode_lines, episode_terms, recall_episodes
from eidrum.recall import resume_intent
from eidrum.storage import Store


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / "memory.sqlite")

    def put(self, chat, content, role="user"):
        return self.store.append(chat["id"], role, content)

    def task(self, chat, title):
        return self.store.create_agent_task(title, "Проверить работоспособность", ["Подготовить", "Проверить CI"],
                                           project_id=chat["project_id"], recall_scope=self.store.recall_scope(chat), origin_chat=chat["id"])

    def test_resume_phrases_and_latest_explicit_checkpoint(self):
        source = self.store.create()
        self.put(source, "Решили обновить EIDRUM")
        checkpoint = self.put(source, "Готово. Следующий этап: проверить CI EIDRUM.", "assistant")
        self.assertTrue(resume_intent("пили дальше"))
        self.assertEqual(episode_terms("пили дальше"), [])
        self.assertEqual(episode_terms("Что осталось по EIDRUM?"), ["eidrum"])
        self.assertFalse(resume_intent("Как настроить EIDRUM?"))
        self.assertTrue(resume_intent("продолжи EIDRUM"))
        rows = recall_episodes(self.store, self.store.create(), "Что осталось по EIDRUM?")
        self.assertEqual(rows[-1]["id"], checkpoint)
        self.assertEqual(rows[-1]["kind"], "next_step")
        self.assertIn("проверить CI", episode_lines(rows)[0][-1])

    def test_resume_format_is_not_a_topic(self):
        for prompt in ("Где мы остановились? Назови только код следующего этапа.",
                       "Где остановились, ответь строго одним кодом без пояснений.",
                       "Что дальше? Назови код этапа.",
                       "Where did we leave off? Return only the code of the next step."):
            self.assertTrue(resume_intent(prompt),prompt)
            self.assertEqual(episode_terms(prompt),[],prompt)
        self.assertEqual(episode_terms("Продолжи код EIDRUM"),["eidrum","код"])
        self.assertEqual(episode_terms("Что осталось по EIDRUM? Ответь кратко."),["eidrum"])
        self.assertEqual(episode_terms("Где мы остановились? Назови только код EIDRUM."),["eidrum"])

    def test_snapshot_uses_latest_checkpoint_not_retrospective_qa(self):
        project=self.store.save_project("Primary")["id"]
        source=self.store.create(project_id=project)
        old=self.put(source,"Следующий шаг OLD-101")
        for i in range(RESUME_SCAN+20):
            self.put(source,f"Архивная запись {i}")
        new=self.put(source,"Решение: следующий этап NEW-204. Осталось проверить его.","assistant")
        self.put(source,"Какой код был у резервной копии?","user")
        self.put(source,"OLD-101","assistant")
        other_project=self.store.save_project("Other")["id"]
        self.put(self.store.create(project_id=other_project),"Следующий этап PROJECT-SECRET")
        private=self.store.add_persona("Private","private",memory_mode="personal")
        self.put(self.store.create(project_id=project,persona_profile_id=private["id"]),"Следующий этап PERSONAL-SECRET")
        target=self.store.create(project_id=project)
        lines,refs,cid=resume_snapshot(self.store,target)
        self.assertEqual(cid,source["id"])
        self.assertEqual([x["message_id"] for x in refs],[new])
        text="\n".join(lines)
        self.assertIn("NEW-204",text)
        for bad in ("OLD-101","PROJECT-SECRET","PERSONAL-SECRET"):
            self.assertNotIn(bad,text)
        self.assertLessEqual(len(RESUME_HEADING)+sum(len(line)+1 for line in lines),RESUME_CHARS)
        self.assertEqual(resume_snapshot(self.store,dict(target,memory_mode="off")),([],[],None))

    def test_snapshot_respects_later_completion_and_ongoing_chat(self):
        source=self.store.create()
        checkpoint=self.put(source,"Следующий этап CHECK-204.", "assistant")
        complete=self.put(source,"Тесты прошли. CHECK-204 завершено.", "assistant")
        for i in range(6):
            self.put(source,"д")
        unrelated=self.store.create()
        self.put(unrelated,"Следующий этап UNRELATED-7.")
        lines,refs,cid=resume_snapshot(self.store,source,has_recent=True)
        self.assertEqual(cid,source["id"])
        self.assertEqual([x["message_id"] for x in refs],[checkpoint,complete])
        self.assertEqual(refs[-1]["kind"],"outcome")
        self.assertIn("завершено","\n".join(lines))
        self.assertNotIn("UNRELATED","\n".join(lines))
        # If the budget only fits one record, preserve the later result.
        lines,refs,cid=resume_snapshot(self.store,source,has_recent=True,budget=len(RESUME_HEADING)+180)
        self.assertEqual([x["message_id"] for x in refs],[complete])
        self.assertLessEqual(len(RESUME_HEADING)+sum(len(line)+1 for line in lines),len(RESUME_HEADING)+180)

    def test_snapshot_keeps_tail_of_long_message_and_fallback(self):
        source=self.store.create()
        marker=self.put(source,"Длинный отчёт: "+"данные "*1300+"\n**Дальше:** проверить TAIL-901.", "assistant")
        target=self.store.create()
        lines,refs,cid=resume_snapshot(self.store,target)
        self.assertIn("TAIL-901","\n".join(lines))
        self.assertEqual([x["message_id"] for x in refs],[marker])
        self.put(self.store.create(),"Обычный разговор без рабочей точки.")
        self.assertEqual(resume_snapshot(self.store,target),([],[],None))

    def test_named_resume_prefers_recent_equal_relevance_hits(self):
        source=self.store.create()
        for i in range(95):
            self.put(source,f"Следующий этап EIDRUM OLD-{i}")
        current=self.put(source,"Следующий этап EIDRUM NEW-204","assistant")
        target=self.store.create()
        records=self.store.recall_messages(target,["eidrum"],prefer_recent=True)
        self.assertEqual(records[0]["id"],current)
        rows=recall_episodes(self.store,target,"Продолжи EIDRUM")
        self.assertEqual(rows[-1]["id"],current)

    def test_exact_checkpoint_code_declines_ambiguity_or_conflicting_state(self):
        prompt="Назови только код следующего этапа."
        self.assertTrue(resume_intent(prompt))
        self.assertEqual(episode_terms(prompt),[])
        for text in ("Следующий этап TASK-19 или TASK-20.", "Следующий этап TASK-19. Готово.",
                     "Если тест прошёл, следующий этап TASK-19.", "Следующий этап TASK-19. Осталось проверить tmp-2.",
                     "Следующий этап TASK-19. Осталось не проверять его.",
                     "Решение: следующий этап TASK-19. Это просто пример."):
            project=self.store.save_project("Case "+str(len(text))+" "+str(hash(text)))["id"]
            self.put(self.store.create(project_id=project),text)
            self.assertIsNone(exact_checkpoint_code(self.store,self.store.create(project_id=project),prompt),text)
        project=self.store.save_project("Exact")["id"]
        source=self.store.create(project_id=project)
        mid=self.put(source,"Следующий этап TASK-19.")
        target=self.store.create(project_id=project)
        code,ref=exact_checkpoint_code(self.store,target,prompt)
        self.assertEqual((code,ref["message_id"]),("TASK-19",mid))
        self.assertIsNone(exact_checkpoint_code(self.store,target,"Где мы остановились?"))
        self.assertIsNone(exact_checkpoint_code(self.store,dict(target,memory_mode="off"),prompt))
        fact=self.store.add_memory("TASK-20",fact_key="код следующего этапа",project_id=project)
        self.assertIsNone(exact_checkpoint_code(self.store,target,prompt))
        # A fresh project tests a completed board entry and later archive state.
        project=self.store.save_project("Board")["id"]
        source=self.store.create(project_id=project)
        self.put(source,"Следующий этап TASK-19.")
        target=self.store.create(project_id=project)
        task=self.task(source,"TASK-19")
        self.store.update_agent_task(task["id"],status="completed")
        self.assertIsNone(exact_checkpoint_code(self.store,target,prompt))
        self.store.delete_agent_task(task["id"])
        self.put(source,"TASK-19 завершено.")
        self.assertIsNone(exact_checkpoint_code(self.store,target,prompt))

    def test_tight_resume_budget_keeps_latest_checkpoint(self):
        source = self.store.create()
        self.put(source, "Решили обновить EIDRUM " + "текст " * 100)
        mid = self.put(source, "Следующий этап: проверить CI EIDRUM")
        rows = recall_episodes(self.store, self.store.create(), "Что осталось по EIDRUM?")
        lines, sources = episode_lines(rows, 170, prefer_latest=True)
        self.assertEqual(sources[-1]["message_id"], mid)
        self.assertLessEqual(sum(len(line)+1 for line in lines), 170)

    def test_mixed_scope_does_not_cross_link_private_and_shared_events(self):
        persona = self.store.add_persona("Private", "private", memory_mode="personal")
        private = self.store.create(persona_profile_id=persona["id"])
        shared = self.store.create()
        decision = self.put(private, "Решили исправить TICKET-42")
        outcome = self.put(shared, "TICKET-42 исправлено")
        self.store.update_persona(persona["id"], memory_mode="mixed")
        target = self.store.create(persona_profile_id=persona["id"])
        rows = recall_episodes(self.store, target, "Хронология TICKET-42")
        self.assertEqual([r["id"] for r in rows], [decision, outcome])
        self.assertIsNone(rows[-1]["related_decision_id"])

    def test_cross_chat_candidate_uses_exact_technical_anchor(self):
        old, new, target = [self.store.create() for _ in range(3)]
        decision = self.put(old, "Решили исправить TICKET-42")
        result = self.put(new, "TICKET-42 исправлено", "assistant")
        rows = recall_episodes(self.store, target, "Хронология TICKET-42")
        self.assertEqual([r["id"] for r in rows], [decision, result])
        self.assertEqual(rows[-1]["related_decision_id"], decision)
        self.assertEqual(rows[-1]["relation"], "cross_chat_anchor_candidate")
        lines, refs = episode_lines(rows)
        self.assertIn("другого чата", lines[-1])
        self.assertEqual(refs[-1]["anchor"], "TICKET-42")
        self.assertEqual(refs[-1]["related_decision_id"], decision)

    def test_no_cross_chat_link_for_unqualified_name_or_ambiguous_decision(self):
        one, two, three, target = [self.store.create() for _ in range(4)]
        self.put(one, "Решили обновить EIDRUM")
        self.put(two, "EIDRUM исправлено")
        rows = recall_episodes(self.store, target, "Хронология EIDRUM")
        self.assertIsNone(rows[-1]["related_decision_id"])
        self.put(one, "Решили обновить TICKET-99")
        self.put(two, "Решили отключить TICKET-99")
        outcome = self.put(three, "TICKET-99 исправлено")
        rows = recall_episodes(self.store, target, "Хронология TICKET-99")
        self.assertIsNone(next(r for r in rows if r["id"] == outcome)["related_decision_id"])

    def test_semantic_seed_only_if_scored_and_visible(self):
        a, b, target = [self.store.create() for _ in range(3)]
        decision = self.put(a, "Решили заменить АКБ TICKET-42")
        outcome = self.put(b, "TICKET-42 исправлено")
        private = self.store.add_persona("Private", "secret", memory_mode="personal")
        secret = self.put(self.store.create(persona_profile_id=private["id"]), "Решили заменить АКБ TICKET-42 SECRET")
        seeds = [{"id": secret, "created": 0, "semantic_score": .99},
                 {"id": decision, "created": 0, "semantic_score": .91},
                 {"id": outcome, "created": 0, "semantic_score": .90}]
        # Hidden candidate is deliberately first; it must never be shown.
        rows = recall_episodes(self.store, target, "Хронология аккумулятора", semantic_records=seeds)
        self.assertIn(decision, [r["id"] for r in rows])
        self.assertNotIn(secret, [r["id"] for r in rows])
        rows = recall_episodes(self.store, target, "Хронология аккумулятора", semantic_records=seeds[1:])
        self.assertEqual([r["id"] for r in rows], [decision, outcome])
        self.assertEqual(rows[-1]["related_decision_id"], decision)
        self.assertEqual(recall_episodes(self.store, target, "Хронология аккумулятора", semantic_records=[
            {"id": decision, "created": 0, "semantic_score": .4}]), [])
        self.assertEqual(recall_episodes(self.store, target, "Хронология аккумулятора", semantic_records=[
            {"id": decision, "created": 0}]), [])
        self.assertEqual(recall_episodes(self.store, dict(target, memory_mode="off"), "Хронология аккумулятора", semantic_records=seeds), [])

    def test_task_checkpoint_scopes_status_and_no_mutation(self):
        project = self.store.save_project("One")["id"]
        other_project = self.store.save_project("Two")["id"]
        old = self.store.create(project_id=project)
        target = self.store.create(project_id=project)
        a = self.task(old, "EIDRUM память")
        self.store.update_agent_task(a["id"], step_index=0, step_status="completed", note="Файлы готовы")
        self.store.update_agent_task(a["id"], status="paused", step_index=1, step_status="blocked", note="CI недоступен")
        complete = self.task(old, "EIDRUM законченная")
        self.store.update_agent_task(complete["id"], status="completed")
        self.task(self.store.create(project_id=other_project), "EIDRUM OTHER_PROJECT")
        persona = self.store.add_persona("Private", "private", memory_mode="personal")
        secret = self.task(self.store.create(project_id=project, persona_profile_id=persona["id"]), "EIDRUM SECRET")
        self.store.create_agent_task("EIDRUM OFF", "Goal", ["Next"], project_id=project, recall_scope=-1, origin_chat=target["id"])
        before = self.store.get_agent_task(a["id"])
        context = task_checkpoints(self.store, target, "Продолжи EIDRUM")
        self.assertLessEqual(len(context), TASK_CHARS)
        for marker in ("EIDRUM память", "CI недоступен", "заблокирован", "Файлы готовы", "на паузе"):
            self.assertIn(marker, context)
        for marker in ("законченная", "OTHER_PROJECT", "SECRET", "EIDRUM OFF"):
            self.assertNotIn(marker, context)
        self.assertEqual(self.store.get_agent_task(a["id"]), before)
        self.assertIn("не найдена в доступной области", task_checkpoints(self.store, target, f"Продолжи задачу #{secret['id']}"))
        self.assertNotIn("SECRET", task_checkpoints(self.store, target, f"Продолжи задачу #{secret['id']}"))
        self.assertIn("завершена", task_checkpoints(self.store, target, f"Продолжи задачу #{complete['id']}"))
        self.assertEqual(task_checkpoints(self.store, dict(target, memory_mode="off"), "Продолжи EIDRUM"), "")

    def test_context_free_existing_chat_does_not_inject_other_tasks(self):
        source, target = [self.store.create() for _ in range(2)]
        self.task(source, "EIDRUM")
        self.assertEqual(task_checkpoints(self.store, target, "пили дальше", has_recent=True), "")
        self.assertIn("EIDRUM", task_checkpoints(self.store, target, "пили дальше", has_recent=False))
        self.assertEqual(task_checkpoints(self.store, target, "Продолжи НЕСУЩЕСТВУЮЩЕЕ"), "")


class ContinuationApiTests(unittest.TestCase):
    def setUp(self):
        from test_app import Tests
        self.fixture = Tests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.store = self.fixture.server.store

    def send(self, chat, prompt):
        return [json.loads(line) for line in self.fixture.call("/api/chats/"+chat["id"]+"/send", "POST",
                {"message": prompt, "model": "mock:8b"}, raw=True).splitlines()]

    def test_task_and_checkpoint_reach_model_without_starting_agent(self):
        source = self.store.create(model="mock:8b")
        target = self.store.create(model="mock:8b")
        self.store.append(source["id"], "user", "Решили обновить EIDRUM")
        mid = self.store.append(source["id"], "assistant", "Готово. Следующий этап: проверить CI EIDRUM.")
        task = self.store.create_agent_task("EIDRUM", "Проверка", ["Проверить CI"], origin_chat=source["id"])
        self.store.update_agent_task(task["id"], status="paused")
        frames = self.send(target, "Продолжи EIDRUM")
        prompt = self.fixture.provider.last_messages[0]["content"]
        self.assertIn("СОХРАНЁННЫЕ ЗАДАЧИ", prompt)
        self.assertIn("на паузе", prompt)
        self.assertIn("намеченный шаг", prompt)
        self.assertIn("проверить CI", prompt)
        self.assertIn(mid, [r["message_id"] for r in next(f for f in frames if f["type"]=="done")["episode_sources"]])
        self.assertEqual(self.store.get_agent_task(task["id"])["status"], "paused")
        self.send(self.store.create(model="mock:8b"), "Продолжи неизвестную тему XYZ987")
        prompt = self.fixture.provider.last_messages[0]["content"]
        self.assertNotIn("СОХРАНЁННЫЕ ЗАДАЧИ", prompt)
        self.assertNotIn("АРХИВ ДИАЛОГОВ", prompt)
        self.send(self.store.create(model="mock:8b"), "Продолжи задачу #999999")
        prompt = self.fixture.provider.last_messages[0]["content"]
        self.assertIn("не найдена в доступной области", prompt)
        self.assertNotIn("АРХИВ ДИАЛОГОВ", prompt)

    def test_long_history_resume_isolated_from_replayed_old_answer(self):
        # Reproduce the actual live benchmark: 1024 archived records, followed
        # by a historical lookup that repeats the old code in the same chat.
        from benchmark.live_memory import build_cases
        self.fixture.server.summaries.close()
        cases = build_cases(self.store,"mock:8b",1023)
        _,source,old_prompt,old_answer,_ = next(c for c in cases if c[0]=="deep_summary")
        _,target,resume_prompt,expected,_ = next(c for c in cases if c[0]=="resume")
        checkpoint=self.store.recent_messages(source["id"],1)[0]["id"]
        self.store.append(source["id"],"user",old_prompt)
        self.store.append(source["id"],"assistant",old_answer)
        # Exact identifier extraction does not even wait for a busy GPU.
        self.fixture.server.gpu_lock.acquire()
        try:
            frames=self.send(target,resume_prompt)
        finally:
            self.fixture.server.gpu_lock.release()
        self.assertIsNone(self.fixture.provider.last_messages)
        done=next(f for f in frames if f["type"]=="done")
        self.assertEqual("".join(f["text"] for f in frames if f["type"]=="delta"),expected)
        self.assertTrue(done["route"]["checkpoint_extract"])
        self.assertEqual([r["message_id"] for r in done["episode_sources"]],[checkpoint])
        self.assertEqual(done["grounding"]["sources"][0]["message_id"],checkpoint)
        self.assertEqual(done["grounding"]["sources"][0]["kind"],"user")
        self.assertEqual(self.store.get(target["id"])["messages"][-1]["episode_sources"],done["episode_sources"])
        # The broader generative continuation uses the same snapshot with no
        # stale competing archive sources, even when the exact shortcut is not eligible.
        self.store.delete(target["id"])
        target=self.store.create(model="mock:8b",project_id=source["project_id"])
        frames=self.send(target,"Где мы остановились? Назови строго один код следующего этапа.")
        system=self.fixture.provider.last_messages[0]["content"]
        self.assertIn("ПОСЛЕДНЯЯ РАБОЧАЯ ТОЧКА",system)
        self.assertIn(expected,system)
        self.assertNotIn(old_answer,system)
        self.assertNotIn("КОНСПЕКТ ИСТОРИИ",system)
        self.assertNotIn("СВЯЗАННЫЕ ВОСПОМИНАНИЯ",system)
        done=next(f for f in frames if f["type"]=="done")
        refs=done["episode_sources"]
        self.assertEqual([r["message_id"] for r in refs],[checkpoint])
        self.assertEqual(self.store.get(target["id"])["messages"][-1]["episode_sources"],refs)
        self.assertGreaterEqual(done["grounding"]["available_count"],1)
        self.assertIn("[E1]",system)
        # An explicit old-history lookup still has access to the old code.
        self.send(self.store.create(model="mock:8b",project_id=source["project_id"]),old_prompt)
        self.assertIn(old_answer,self.fixture.provider.last_messages[0]["content"])

    def test_semantic_hits_passed_to_episode_retrieval_and_refs_persist(self):
        a,b,t = [self.store.create(model="mock:8b") for _ in range(3)]
        decision = self.store.append(a["id"], "user", "Решили заменить АКБ TICKET-42")
        outcome = self.store.append(b["id"], "assistant", "TICKET-42 исправлено")
        records = []
        with self.store.connect() as db:
            for mid in (decision, outcome):
                row = db.execute("SELECT id,chat_id,role,content,created,persona_name FROM messages WHERE id=?", (mid,)).fetchone()
                records.append({**dict(row), "semantic_score": .95})
        with patch.object(self.fixture.server.semantic, "search", return_value=(records, {}, [])) as search:
            frames = self.send(t, "Хронология аккумулятора")
            self.assertEqual(search.call_count, 1)
        refs = next(f for f in frames if f["type"]=="done")["episode_sources"]
        self.assertEqual(refs[-1]["related_decision_id"], decision)
        self.assertEqual(refs[-1]["relation"], "cross_chat_anchor_candidate")
        self.assertEqual(self.store.get(t["id"])["messages"][-1]["episode_sources"], refs)
