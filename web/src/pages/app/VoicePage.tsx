import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Mic, Pause, Play, Square, Ticket, Volume2, VolumeX, X } from 'lucide-react';
import { WorkspaceLayout } from '../../components/WorkspaceLayout';
import { useAuth } from '../../context/AuthContext';
import { api, TicketDraft } from '../../lib/api';

interface VoiceTurn {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  messageId?: string | null;
  audioUrl?: string | null;
  durationLabel?: string;
}

type StageState = 'idle' | 'listening' | 'stt' | 'guardrails' | 'agent' | 'tts' | 'done';

const BAR_HEIGHTS = [26, 48, 72, 40, 88, 64, 96, 54, 78, 38, 68, 46];

export const VoicePage: React.FC = () => {
  const { session, token } = useAuth();
  const [threadId, setThreadId] = useState<string>(() => `voice-${Math.random().toString(36).slice(2, 10)}`);
  const [turns, setTurns] = useState<VoiceTurn[]>([]);
  const [stage, setStage] = useState<StageState>('idle');
  const [transcript, setTranscript] = useState('');
  const [sttInfo, setSttInfo] = useState<string>('Tap the orb and speak your HR or IT question');
  const [muted, setMuted] = useState(false);
  const [playingTurnId, setPlayingTurnId] = useState<string | null>(null);
  const [seconds, setSeconds] = useState(0);
  const [pendingDraft, setPendingDraft] = useState<TicketDraft | null>(null);
  const [error, setError] = useState<string | null>(null);

  const mediaRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current) window.clearInterval(timerRef.current);
      audioRef.current?.pause();
    };
  }, []);

  const formatTimer = (s: number) =>
    `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

  const playBlob = useCallback(
    async (url: string, turnId?: string, manual = false) => {
      if (muted && !manual) return;
      if (turnId && playingTurnId === turnId && audioRef.current && !audioRef.current.paused) {
        audioRef.current.pause();
        setPlayingTurnId(null);
        return;
      }
      try {
        audioRef.current?.pause();
        const el = new Audio(url);
        el.volume = 1.0;
        el.onended = () => setPlayingTurnId(null);
        el.onerror = () => {
          setPlayingTurnId(null);
          if (manual) setError('Could not play the audio response.');
        };
        audioRef.current = el;
        setPlayingTurnId(turnId || null);
        await el.play();
      } catch {
        setPlayingTurnId(null);
        if (manual) setError('Playback was blocked by the browser. Please tap Play again.');
      }
    },
    [muted, playingTurnId],
  );

  const processTranscript = useCallback(
    async (text: string) => {
      if (!token) return;
      setTurns((prev) => [...prev, { id: `u-${Date.now()}`, role: 'user', text }]);
      setStage('guardrails');

      let answerText = '';
      let messageId: string | null = null;
      let nextDraft: TicketDraft | null = null;

      try {
        await api.streamChat(
          token,
          { message: text, thread_id: threadId, input_mode: 'voice' },
          (event, data) => {
            if (event === 'meta' && typeof data.thread_id === 'string') {
              setThreadId(data.thread_id);
            } else if (event === 'status') {
              const s = String(data.text || '').toLowerCase();
              if (s.includes('search') || s.includes('tool') || s.includes('generat') || s.includes('ticket')) {
                setStage('agent');
              }
            } else if (event === 'token') {
              setStage('agent');
              answerText += String(data.text || '');
            } else if (event === 'message') {
              answerText = String(data.text || '');
            } else if (event === 'retract') {
              answerText = String(data.text || '');
            } else if (event === 'ticket_draft') {
              nextDraft = (data.draft || data) as TicketDraft;
            } else if (event === 'done') {
              messageId = (data.message_id as string) || null;
            }
          },
        );

        if (nextDraft) {
          setPendingDraft(nextDraft);
          answerText =
            answerText ||
            'I drafted a support ticket for you. Please tap Confirm in the card below to create it on monday.com.';
        }

        let audioUrl: string | null = null;
        if (messageId) {
          setStage('tts');
          try {
            const mp3 = await api.speak(token, messageId);
            audioUrl = URL.createObjectURL(mp3);
          } catch {
            audioUrl = null;
          }
        }

        const finalText = answerText.trim() || 'I processed your request.';
        const turnId = `a-${Date.now()}`;
        setTurns((prev) => [
          ...prev,
          {
            id: turnId,
            role: 'assistant',
            text: finalText,
            messageId,
            audioUrl,
            durationLabel: audioUrl ? 'MP3' : undefined,
          },
        ]);
        setStage('done');
        if (audioUrl) await playBlob(audioUrl, turnId, false);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Voice pipeline error.');
        setStage('idle');
      }
    },
    [token, threadId, playBlob],
  );

  const stopRecording = useCallback(() => {
    if (timerRef.current) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (mediaRef.current && mediaRef.current.state !== 'inactive') {
      mediaRef.current.stop();
    }
  }, []);

  const startRecording = useCallback(async () => {
    if (!token) return;
    setError(null);
    setPendingDraft(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      chunksRef.current = [];
      mr.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: mr.mimeType || 'audio/webm' });
        if (blob.size < 400) {
          setStage('idle');
          setSttInfo('No speech detected. Tap the mic and try again.');
          return;
        }
        setStage('stt');
        setSttInfo('Transcribing speech...');
        try {
          const res = await api.transcribe(token, blob, 'voice.webm');
          const clean = res.transcript?.trim() || '';
          if (!clean) {
            setStage('idle');
            setSttInfo('Could not catch that. Please speak clearly and try again.');
            return;
          }
          setTranscript(clean);
          setSttInfo(`Transcribed · ${res.duration_s ? `${res.duration_s.toFixed(1)}s` : 'ready'}`);
          await processTranscript(clean);
        } catch (err) {
          setError(err instanceof Error ? err.message : 'Transcription failed.');
          setStage('idle');
        }
      };
      mr.start();
      mediaRef.current = mr;
      setSeconds(0);
      setTranscript('');
      setStage('listening');
      setSttInfo('Listening... tap Stop when finished');
      timerRef.current = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    } catch {
      setError('Microphone permission denied. Please enable mic access in your browser.');
      setStage('idle');
    }
  }, [token, processTranscript]);

  const handleConfirmDraft = async (action: 'confirm' | 'cancel') => {
    if (!token || !pendingDraft) return;
    const draft = pendingDraft;
    setPendingDraft(null);
    setStage('agent');
    try {
      await api.streamChat(
        token,
        {
          thread_id: threadId,
          input_mode: 'voice',
          resume: { draft_id: draft.draft_id, action, draft_hash: draft.draft_hash },
        },
        (event, data) => {
          if (event === 'message' || event === 'token') {
            const msg = String(data.text || '');
            if (msg) {
              setTurns((prev) => [...prev, { id: `t-${Date.now()}`, role: 'assistant', text: msg }]);
            }
          }
        },
      );
      setStage('done');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ticket confirmation failed.');
      setStage('idle');
    }
  };

  const resetSession = () => {
    stopRecording();
    audioRef.current?.pause();
    setPlayingTurnId(null);
    turns.forEach((t) => {
      if (t.audioUrl) URL.revokeObjectURL(t.audioUrl);
    });
    setTurns([]);
    setTranscript('');
    setPendingDraft(null);
    setStage('idle');
    setSeconds(0);
    setThreadId(`voice-${Math.random().toString(36).slice(2, 10)}`);
    setSttInfo('Tap the orb and speak your HR or IT question');
  };

  const isListening = stage === 'listening';
  const sttDone = ['guardrails', 'agent', 'tts', 'done'].includes(stage);
  const guardDone = ['agent', 'tts', 'done'].includes(stage);
  const agentDone = ['tts', 'done'].includes(stage);
  const ttsDone = stage === 'done';

  const rightPanel = (
    <div className="p-5 flex flex-col h-full">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-[15px] font-bold text-[#0b0b10]">Voice session</h2>
        <span className="px-2.5 py-0.5 rounded-full bg-[#f1f1f7] font-mono text-[11px] font-semibold text-[#5d5d6b]">
          {formatTimer(seconds)}
        </span>
      </div>

      <div className="flex-1 overflow-y-auto space-y-3">
        {turns.length === 0 && (
          <div className="p-4 rounded-2xl bg-[#f5f5fa] text-[12.5px] text-[#6d6d7c] leading-relaxed">
            Your live voice transcript and spoken responses will appear here.
          </div>
        )}

        {turns.map((t) =>
          t.role === 'user' ? (
            <div key={t.id} className="p-3.5 rounded-2xl bg-white border border-[#ececf3]">
              <div className="text-[11px] font-semibold text-[#7d7d8e] mb-1">You</div>
              <div className="text-[13px] text-[#0b0b10] leading-snug">{t.text}</div>
            </div>
          ) : (
            <div key={t.id} className="p-3.5 rounded-2xl bg-[#fdf2f8] border border-[#f5d0e6] space-y-2.5">
              <div className="text-[11px] font-semibold text-[#b80c68]">Ally</div>
              <div className="text-[13px] text-[#2a1220] leading-snug">{t.text}</div>
              {t.audioUrl && (
                <button
                  type="button"
                  onClick={() => playBlob(t.audioUrl!, t.id, true)}
                  className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl bg-white/80 hover:bg-white transition-colors"
                >
                  <span className="w-7 h-7 rounded-full bg-[#c80f72] text-white flex items-center justify-center shrink-0">
                    {playingTurnId === t.id ? (
                      <Pause className="w-3 h-3 fill-current" />
                    ) : (
                      <Play className="w-3 h-3 fill-current ml-0.5" />
                    )}
                  </span>
                  <span className="flex items-center gap-0.5 h-4 flex-1">
                    {[40, 70, 50, 90, 60, 35, 80, 50].map((h, i) => (
                      <span
                        key={i}
                        className={`w-1 rounded-full ${playingTurnId === t.id ? 'bg-[#c80f72] voice-bar' : 'bg-[#c80f72]/70'}`}
                        style={{ height: `${h}%`, animationDelay: `${i * 0.08}s` }}
                      />
                    ))}
                  </span>
                  <span className="text-[11px] font-mono text-[#7c7c8d]">
                    {playingTurnId === t.id ? 'Playing' : t.durationLabel || 'Play'}
                  </span>
                </button>
              )}
            </div>
          ),
        )}
      </div>

      <div className="mt-4 p-3.5 rounded-2xl bg-[#fffbeb] border border-[#fde68a] text-[12px] text-[#92400e] leading-snug">
        Tip: say <strong>&quot;create a ticket&quot;</strong> and Ally will ask you to confirm first before creating it on monday.com.
      </div>
    </div>
  );

  return (
    <WorkspaceLayout
      variant="employee"
      title="Voice"
      subtitle="Speak naturally — same guardrails as text"
      onPrimaryAction={resetSession}
      rightPanel={rightPanel}
      bodyClassName="p-5 md:p-7 flex flex-col"
    >
      <div className="flex-1 min-h-[540px] rounded-[28px] bg-[#0b0b10] text-white relative flex flex-col items-center justify-between p-8 overflow-hidden shadow-xl">
        {/* Status pill */}
        <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full bg-white/10 border border-white/10 text-[12.5px] font-semibold">
          <span
            className={`w-2 h-2 rounded-full ${
              isListening ? 'bg-[#34d399] animate-pulse' : stage === 'idle' ? 'bg-[#8c8c9e]' : 'bg-[#e5389e] animate-pulse'
            }`}
          />
          <span>
            {stage === 'idle' && 'Ready to listen'}
            {stage === 'listening' && `Listening... ${formatTimer(seconds)}`}
            {stage === 'stt' && 'Transcribing audio...'}
            {stage === 'guardrails' && 'Checking guardrails...'}
            {stage === 'agent' && 'Running agent...'}
            {stage === 'tts' && 'Synthesizing voice...'}
            {stage === 'done' && 'Response ready'}
          </span>
        </div>

        {/* Center Orb + Waveform + Transcript */}
        <div className="flex flex-col items-center text-center max-w-2xl w-full my-auto py-6">
          <button
            type="button"
            onClick={isListening ? stopRecording : startRecording}
            disabled={stage === 'stt' || stage === 'guardrails' || stage === 'agent' || stage === 'tts'}
            className={`w-36 h-36 rounded-full flex items-center justify-center relative transition-transform active:scale-95 ${
              isListening
                ? 'bg-gradient-to-br from-[#e5389e] to-[#b80c68] mic-pulse'
                : 'bg-gradient-to-br from-[#c80f72] to-[#e5389e] hover:scale-105 shadow-[0_0_50px_rgba(200,15,114,0.45)]'
            }`}
          >
            <span className="absolute -inset-6 rounded-full border border-[#34d399]/20" />
            <Mic className="w-12 h-12 text-white" strokeWidth={2} />
          </button>

          {/* Animated Green Waveform */}
          <div className="flex items-center justify-center gap-1.5 h-11 mt-9">
            {BAR_HEIGHTS.map((h, i) => (
              <span
                key={i}
                className={`w-1.5 rounded-full bg-[#34d399] transition-all ${
                  isListening || stage === 'tts' ? 'voice-bar' : 'opacity-40'
                }`}
                style={{
                  height: `${isListening || stage === 'tts' ? h : Math.max(18, h * 0.35)}%`,
                  animationDelay: `${i * 0.08}s`,
                }}
              />
            ))}
          </div>

          <h2 className="mt-7 text-[26px] md:text-[32px] font-extrabold tracking-[-0.03em] leading-tight max-w-xl">
            {transcript ? `“${transcript}”` : '“Ask about leave, VPN, or tickets”'}
          </h2>
          <p className="mt-2.5 text-[13px] font-mono text-[#34d399]">{sttInfo}</p>
          {error && (
            <div className="mt-4 px-4 py-2 rounded-xl bg-rose-500/20 border border-rose-400/40 text-rose-200 text-xs">
              {error}
            </div>
          )}

          {pendingDraft && (
            <div className="mt-6 w-full max-w-md p-4 rounded-2xl bg-white/10 border border-white/15 text-left space-y-3">
              <div className="flex items-center gap-2 font-bold text-sm">
                <Ticket className="w-4 h-4 text-[#f472b6]" />
                Confirm {pendingDraft.category} ticket: {pendingDraft.summary}
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => handleConfirmDraft('cancel')}
                  className="px-3.5 py-1.5 rounded-lg bg-white/10 text-xs font-semibold"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => handleConfirmDraft('confirm')}
                  className="px-3.5 py-1.5 rounded-lg bg-[#e5389e] text-white text-xs font-semibold"
                >
                  Confirm &amp; create
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Pipeline Chips & Controls */}
        <div className="flex flex-col items-center gap-6 w-full">
          <div className="flex flex-wrap items-center justify-center gap-2">
            {[
              { label: 'Speech-to-text', active: sttDone || stage === 'stt', done: sttDone },
              { label: 'Guardrails', active: guardDone || stage === 'guardrails', done: guardDone },
              { label: 'Agent · RAG / MCP', active: agentDone || stage === 'agent', done: agentDone },
              { label: 'Text-to-speech', active: ttsDone || stage === 'tts', done: ttsDone },
            ].map((chip) => (
              <span
                key={chip.label}
                className={`px-3.5 py-1.5 rounded-full text-[11.5px] font-semibold border transition-colors ${
                  chip.done
                    ? 'bg-[#c80f72] border-[#c80f72] text-white'
                    : chip.active
                      ? 'bg-white/15 border-[#e5389e] text-white'
                      : 'bg-white/5 border-white/15 text-[#9898a8]'
                }`}
              >
                {chip.done ? '✓ ' : ''}
                {chip.label}
              </span>
            ))}
          </div>

          <div className="flex items-center gap-4">
            <button
              type="button"
              onClick={resetSession}
              title="Reset voice session"
              className="w-11 h-11 rounded-full bg-white/10 hover:bg-white/20 flex items-center justify-center transition-colors"
            >
              <X className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={isListening ? stopRecording : startRecording}
              title={isListening ? 'Stop recording' : 'Start speaking'}
              className="w-14 h-14 rounded-full bg-[#34d399] hover:bg-[#10b981] text-[#052e20] flex items-center justify-center shadow-lg transition-colors"
            >
              {isListening ? (
                <Square className="w-5 h-5 fill-current" />
              ) : (
                <Mic className="w-6 h-6" />
              )}
            </button>
            <button
              type="button"
              onClick={() => setMuted((v) => !v)}
              title={muted ? 'Unmute audio' : 'Mute audio'}
              className="w-11 h-11 rounded-full bg-white/10 hover:bg-white/20 flex items-center justify-center transition-colors"
            >
              {muted ? <VolumeX className="w-4 h-4 text-rose-300" /> : <Volume2 className="w-4 h-4" />}
            </button>
          </div>
          <div className="text-[11px] text-[#7c7c8d]">
            Authenticated as {session?.employee_id} · Spoken inputs pass identical guardrails
          </div>
        </div>
      </div>
    </WorkspaceLayout>
  );
};
