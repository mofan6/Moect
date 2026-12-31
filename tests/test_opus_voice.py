"""Offline OPUS_RAW_V1 fixtures. No recording, account or model required."""
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from core.media_codec import MediaCodec
from wx4.voice import ogg_opus, voice_extension


HEADER = b'#!OPUS_RAW_V1\x02\x01\x00'
SILENCE = b'\xf8\xff\xfe'


def raw_voice(*packets, header=HEADER):
    return header + b''.join(struct.pack('<H', len(p)) + p for p in packets)


class OpusTests(unittest.TestCase):
    def setUp(self):
        self.target = Path(self.enterContext(tempfile.TemporaryDirectory()))/'playback.wav'
        self.codec = MediaCodec(lambda: None)

    def check_audio(self, blob, samples):
        self.assertEqual(self.codec.audio(blob, self.target), self.target, self.codec.audio_reason)
        with wave.open(str(self.target), 'rb') as audio:
            self.assertEqual((audio.getnchannels(), audio.getframerate(), audio.getsampwidth()), (1, 24000, 2))
            self.assertEqual(audio.getnframes(), samples)
            self.assertEqual(len(audio.readframes(samples)), samples * 2)

    def test_mono_voice_and_standard_container(self):
        blob = raw_voice(*[b'\xb8\xff\xfe']*147)
        self.check_audio(blob, 70560)
        ogg, _ = ogg_opus(blob, lambda: None)
        self.check_audio(ogg, 70560)
        self.assertEqual(voice_extension(blob), '.opusraw')
        self.assertEqual(voice_extension(b'\x02#!SILK_V3'), '.silk')

    def test_frame_counts_loss_and_ogg_segment_boundary(self):
        # 2.5, 5, 10, 20 (lost), 20, 40 and 60 ms. One packet is exactly 255 bytes.
        blob = raw_voice(b'\x80\xff\xfe', b'\x88\xff\xfe', b'\x90\xff\xfe', b'',
                         SILENCE + bytes(252), b'\xf9' + b'\xff\xfe'*2, b'\xfb\x03' + b'\xff\xfe'*3,
                         header=b'#!OPUS_RAW_V1\x04\x02\x00')
        self.check_audio(blob, 3780)

    def test_reject_bad_envelopes_without_starting_ffmpeg(self):
        good = raw_voice(SILENCE)
        with patch.object(self.codec, '_run', side_effect=AssertionError('invalid packet passed to FFmpeg')):
            for blob in (HEADER[:14], HEADER, good[:-1], good+b'\x01', raw_voice(b''), raw_voice(b'\xff'),
                         raw_voice(b'\xff\x00'), raw_voice(b'\xff\x07'), raw_voice(bytes(65535)),
                         good[:13]+b'\x05'+good[14:], good[:14]+b'\x00'+good[15:], good+b'\0\0'*30000):
                with self.subTest(length=len(blob)):
                    self.assertIsNone(self.codec.audio(blob, self.target))
                    self.assertEqual(self.codec.audio_reason, 'invalid_opus_packets')
                    self.assertFalse(self.target.exists())

    def test_corrupt_payload_does_not_publish_a_partial_clip(self):
        self.assertIsNone(self.codec.audio(raw_voice(SILENCE, b'\xfa\xff\xfe'), self.target))
        self.assertEqual(self.codec.audio_reason, 'opus_decode_failed')
        self.assertFalse(self.target.exists())
        self.check_audio(raw_voice(SILENCE), 480)
        self.assertFalse(self.codec.audio_reason)

    def test_cancel_during_packet_validation(self):
        def abort():
            raise InterruptedError()
        with self.assertRaises(InterruptedError):
            ogg_opus(raw_voice(SILENCE), abort)
