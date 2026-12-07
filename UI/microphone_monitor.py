"""Temporary microphone playback through the app's selected output backend."""
import copy
import os
import time


class MicrophoneMonitor:
    def __init__(self, ui, args, state, available=lambda: True):
        self.ui, self.args, self.state, self.available = ui, args, state, available
        self.player = None
        self.token = None

    def start(self, wanted):
        if not self.args.audio:
            raise RuntimeError('Audio output is disabled')
        if not self.available():
            raise RuntimeError('Stop dual listening before monitoring the microphone')
        if self.state.audio_controls_snapshot()[0].get('mute'):
            raise RuntimeError('Unmute audio before using HEAR MYSELF')
        with self.state.lock:
            if self.state.external_audio:
                raise RuntimeError('Another tool owns audio; stop its playback first')
            self.state.external_audio = True
            self.state.external_audio_sink_released = False
            self.state.external_audio_generation = getattr(self.state, 'external_audio_generation', 0) + 1
            self.token = self.state.external_audio_generation
        try:
            deadline = time.monotonic() + 4
            while not self.state.external_audio_sink_released_snapshot():
                if not wanted():
                    return
                if time.monotonic() > deadline:
                    raise RuntimeError('Audio output is busy; try again')
                time.sleep(.02)
            if not wanted():
                return
            args = copy.copy(self.args)
            args.audio_rate, args.output_volume = 48000, None
            args.microphone_monitor = True
            # Local capture needs no network jitter reserve or audio history.
            self.player = self.ui.start_audio_player(args, 2)
            if self.player is None or self.player.poll() is not None:
                raise RuntimeError('Could not open microphone monitoring output')
            self.ui.configure_realtime_audio_path(self.player)
            if getattr(self.player, 'stdin', None) is not None:
                os.set_blocking(self.player.stdin.fileno(), False)
                # Bound pipe latency as well as the ALSA ring; Linux minimum is 4 KiB.
                import fcntl
                try:
                    fcntl.fcntl(self.player.stdin.fileno(), fcntl.F_SETPIPE_SZ, 4096)
                except (OSError, AttributeError):
                    pass
            self._pending = bytearray()
        except Exception:
            self.stop()
            raise

    def submit(self, pcm):
        if self.player is None:
            return
        with self.state.lock:
            owns_output = self.state.external_audio and self.state.external_audio_generation == self.token
        if not owns_output or self.player.poll() is not None:
            raise RuntimeError('Microphone monitoring output disconnected')
        muted = bool(self.state.audio_controls_snapshot()[0].get('mute'))
        pcm = bytes(len(pcm)) if muted else pcm
        if getattr(self.player, 'stdin', None) is None:
            self.player.write(pcm)  # Desktop output adapter.
            return
        self._pending.extend(pcm)
        # 5 ms writes fit PIPE_BUF and remain atomic in nonblocking mode.
        block = 48000 // 200 * 4
        while len(self._pending) >= block:
            data = bytes(self._pending[:block])
            try:
                written = os.write(self.player.stdin.fileno(), data)
            except BlockingIOError:
                # Do not let a delayed output turn live monitoring into an echo.
                if len(self._pending) > block * 4:
                    raise RuntimeError('Monitoring output is too slow; stop and try again')
                return
            except OSError as exc:
                raise RuntimeError('Microphone monitoring output disconnected') from exc
            del self._pending[:written]

    def stop(self):
        player, self.player = self.player, None
        try:
            if player is not None:
                self.ui.stop_audio_player(player)
        finally:
            with self.state.lock:
                if self.token is not None and self.state.external_audio_generation == self.token:
                    self.state.external_audio = False
                    self.state.external_audio_sink_released = True
                self.token = None
