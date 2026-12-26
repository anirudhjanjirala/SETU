"""Offline compatibility checks. No credentials or customer records required."""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import time
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.call_context import CallContext
from server.call_storage import JsonCallRepository, LocalRecordingStorage
from server.configuration import CONFIG_PATH, CallFiles, ConfigurationError, business_config
from server.gemini_session import build_live_config
from server.knowledge import knowledge
from server.main import app
from server.prompt_loader import load_business_config
from server.recorder import CallRecorder
from server.tools import hospital_tools


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.config = business_config.load()
        self.context = CallContext.from_config(self.config, "sample-a", "te")

    def test_existing_yaml(self):
        self.assertEqual(load_business_config(), yaml.safe_load(CONFIG_PATH.read_text("utf8")))
        self.assertEqual(self.config.agent.name, "Neha")
        self.assertEqual(self.config.business.company, "Yashoda Hospitals, Secunderabad")
        self.assertEqual(self.config.branch.name, "Secunderabad")
        self.assertEqual(self.config.voice.default, "te-in-csagent-5")
        self.assertEqual(self.config.languages, ("te", "hi", "ta", "en"))
        self.assertEqual((self.config.hours.start, self.config.hours.end), (time(9), time(20)))
        self.assertEqual(self.config.knowledge_path, knowledge.path)
        self.assertTrue(knowledge.load()["3_doctors"])
        self.assertEqual(self.config.files.directory, CONFIG_PATH.parents[1] / "logs")

    def test_session_and_resume(self):
        cfg = build_live_config(biz=self.config.settings, resumption_handle="sample",
                                active_language="hi", call_direction="outbound")
        self.assertEqual(cfg.speech_config.voice_config.prebuilt_voice_config.voice_name, "te-in-csagent-5")
        self.assertEqual(cfg.response_modalities, ["AUDIO"])
        self.assertEqual(cfg.session_resumption.handle, "sample")
        self.assertIn("[hi]", cfg.system_instruction)
        self.assertIsNotNone(cfg.output_audio_transcription)
        self.assertEqual(cfg.input_audio_transcription.custom_vocabulary, self.config.settings["custom_vocabulary"])
        vad = cfg.realtime_input_config.automatic_activity_detection
        self.assertEqual((vad.silence_duration_ms, vad.prefix_padding_ms), (1000, 250))
        self.assertEqual(cfg.realtime_input_config.activity_handling, "START_OF_ACTIVITY_INTERRUPTS")

    def test_tool_scope(self):
        declarations = build_live_config().tools[0].function_declarations
        self.assertEqual(len(declarations), 16)
        self.assertEqual({item.name for item in declarations}, self.context.enabled_tool_ids)
        enabled = frozenset({"search_doctors"})
        limited = build_live_config(enabled_tool_ids=enabled).tools[0].function_declarations
        self.assertEqual([item.name for item in limited], ["search_doctors"])
        self.assertEqual(hospital_tools.execute("get_hospital_info", {}, enabled)["status"], "ERROR")
        self.assertGreater(hospital_tools.execute("search_doctors", {"query": "cardiology"}, enabled)["count"], 0)

    def test_context_isolation(self):
        other = CallContext.from_config(self.config, "sample-b", "en", "customer-b")
        changed = replace(self.context, active_language="hi", enabled_tool_ids=frozenset())
        self.assertEqual(changed.tenant_id, "local-development")
        self.assertIsNone(changed.customer_id)
        self.assertEqual(other.customer_id, "customer-b")
        self.assertEqual(other.active_language, "en")
        self.assertEqual(len(other.enabled_tool_ids), 16)
        self.assertEqual(self.context.active_language, "te")
        for values in ({"branch_id": ""}, {"call_id": "../escape"}, {"active_language": "xx"},
                       {"enabled_tool_ids": frozenset({"unknown"})}):
            with self.assertRaises(ValueError):
                replace(other, **values)

    def test_local_storage(self):
        with tempfile.TemporaryDirectory() as temp:
            files = CallFiles(Path(temp) / "calls")
            recorder = CallRecorder(self.context.call_id, files.directory)
            recorder.add_user_pcm16(b"\x01\x00" * 512, voiced=True)
            with patch("server.recorder.find_ffmpeg", return_value=None):
                audio = LocalRecordingStorage(files).save(recorder)
            self.assertEqual(Path(audio), Path("calls/call-sample-a.wav"))
            self.assertTrue((Path(temp) / audio).is_file())
            repo = JsonCallRepository(files)
            repo.save(self.context, {"audio_file": audio})
            path = files.directory / "call-sample-a.json"
            self.assertEqual(json.loads(path.read_text("utf8"))["audio_file"], audio)
            with self.assertRaises(FileExistsError):
                repo.save(self.context, {})

    def test_browser_bridge_offline(self):
        # This session stub is confined to the test. The bridge builds its real SDK config.
        class Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                pass

            async def send_realtime_input(self, **payload):
                if "text" in payload:
                    self.greeting = payload["text"]
                if "audio" in payload:
                    self.input = payload["audio"]

            async def receive(self):
                await asyncio.Event().wait()
                yield

        session = Session()
        with tempfile.TemporaryDirectory() as temp:
            files = CallFiles(Path(temp) / "logs")
            with patch.dict(os.environ, GEMINI_API_KEY="offline-test"), \
                    patch("server.main.business_config.load", return_value=replace(self.config, files=files)), \
                    patch("server.main.GeminiLiveProvider") as provider, \
                    patch("server.recorder.find_ffmpeg", return_value=None):
                provider.return_value.connect.return_value = session
                with TestClient(app) as client:
                    with client.websocket_connect("/ws?direction=outbound") as ws:
                        self.assertEqual(ws.receive_json()["state"], "connecting")
                        self.assertEqual(ws.receive_json()["state"], "listening")
                        self.assertEqual(ws.receive_json()["type"], "conv_state")
                        ws.send_bytes(b"\x01\x00" * 512)
                        ws.send_json({"type": "end"})
                        self.assertEqual(ws.receive()["type"], "websocket.close")
            self.assertIn("Outbound call", session.greeting)
            self.assertEqual(session.input.mime_type, "audio/pcm;rate=16000")
            self.assertEqual(len(session.input.data), 1024)
            log, = files.directory.glob("call-*.json")
            payload = json.loads(log.read_text("utf8"))
            self.assertEqual(payload["voice"], "te-in-csagent-5")
            self.assertTrue((Path(temp) / payload["audio_file"]).is_file())

    def test_invalid_configuration_redacts_values(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "business.yaml"
            for values in ({"voice": {"default": "private-value", "options": ["other"]}},
                           {"supported_languages": ["private-value"]}, {"company": ""},
                           {"vad": {"prefix_padding_ms": -1}}, {"branch": None}):
                path.write_text(yaml.safe_dump({**self.config.settings, **values}), "utf8")
                with self.assertRaises(ConfigurationError) as error:
                    business_config.load(path)
                self.assertNotIn("private-value", str(error.exception))
            path.write_text("voice: [private-value", "utf8")
            with self.assertRaisesRegex(ConfigurationError, "syntax"):
                business_config.load(path)
        with self.assertRaises(ConfigurationError):
            CallFiles(Path("../relative"))


if __name__ == "__main__":
    unittest.main()
