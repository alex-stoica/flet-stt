import 'dart:async';
import 'dart:convert';

import 'package:flet/flet.dart';
import 'package:flutter/services.dart';
import 'package:speech_to_text/speech_to_text.dart';
import 'package:speech_to_text/speech_recognition_error.dart';
import 'package:speech_to_text/speech_recognition_result.dart';

import 'transcript.dart';

class SttService extends FletService {
  SttService({required super.control});

  static final _speech = SpeechToText();
  static const _offline = MethodChannel('flet_stt/offline');
  static SttService? _owner;
  static Future<bool>? _initializing;
  static Duration _finalWait = const Duration(seconds: 2);
  static Future<void>? _queue;

  static Future<T> _serial<T>(Future<T> Function() task) {
    final next = (_queue ?? Future<void>.value()).then((_) => task());
    final tail = next.then<void>((_) {}, onError: (Object _) {});
    _queue = tail;
    tail.whenComplete(() {
      if (identical(_queue, tail)) _queue = null;
    });
    return next;
  }

  bool _initialized = false;
  bool _disposed = false;
  bool _stopping = false;
  bool _final = false;
  bool _device = false;
  bool _active = false;
  int _generation = 0;
  int _failures = 0;
  Timer? _timer;
  Timer? _startup;
  Duration? _idle;
  Map<String, dynamic> _args = {};
  final _transcript = Transcript();

  bool get _owns => identical(_owner, this);
  bool get _continuous => !_stopping && _args['continuous'] == true;

  @override
  void init() {
    super.init();
    control.addInvokeMethodListener(_onMethod);
  }

  @override
  void dispose() {
    _disposed = true;
    control.removeInvokeMethodListener(_onMethod);
    if (_owns) _cancel();
    super.dispose();
  }

  static Future<bool> _initialize(Map args) async {
    _finalWait = Duration(
      milliseconds: args['final_timeout_ms'] as int? ?? 2000,
    );
    try {
      return await _speech.initialize(
        onError: (e) => _owner?._error(e),
        onStatus: (s) => _owner?._status(s),
        debugLogging: args['debug_logging'] as bool? ?? false,
        finalTimeout: _finalWait,
      );
    } finally {
      _initializing = null;
    }
  }

  Future<String> _model(String method, String locale) async {
    try {
      return await _offline.invokeMethod<String>(method, locale) ?? 'unknown';
    } on MissingPluginException {
      return 'unsupported';
    } on PlatformException {
      return 'unknown';
    }
  }

  void _emit(String name, Map<String, dynamic> data) {
    if (!_owns || _disposed) return;
    final id = _args['session_id'];
    if (id != null && name != 'sound_level') {
      control.triggerEvent(
        'session',
        jsonEncode({...data, 'id': id, 'name': name}),
      );
    }
    control.triggerEvent(name, jsonEncode(data));
  }

  void _release() {
    _active = false;
    _startup?.cancel();
    _timer?.cancel();
    _generation++;
    _timer = null;
    _args = {};
    _transcript.reset(deduplicate: true);
    if (_owns) _owner = null;
  }

  Future<void> _cancel() {
    if (!_owns) return Future.value();
    final active = _active;
    _release();
    return active ? _serial(() => _speech.cancel()) : Future.value();
  }

  void _done() {
    _emit('status', {'status': 'done', 'restarting': false});
    _release();
  }

  void _fail(String error, bool permanent) {
    _emit('error', {'error': error, 'permanent': permanent});
    _done();
  }

  void _armIdle() {
    _timer?.cancel();
    if (_idle == null) return;
    _timer = Timer(_idle!, () {
      if (_fallback('on_device_timeout')) return;
      _emit('error', {
        'error': _device ? 'on_device_timeout' : 'cloud_recognition_timeout',
        'permanent': false,
      });
      _emit('status', {'status': 'done'});
      unawaited(_cancel());
    });
  }

  bool _fallback(String reason) {
    if (!_device ||
        _stopping ||
        _final ||
        _args['fallback_to_online'] != true) {
      return false;
    }
    _device = false;
    _emit('status', {'status': 'fallback', 'reason': reason});
    _restart(Duration.zero, cancel: true);
    return true;
  }

  void _restart(Duration delay, {bool cancel = false}) {
    _active = false;
    _startup?.cancel();
    _timer?.cancel();
    final generation = ++_generation;
    if (cancel) unawaited(_serial(() => _speech.cancel()));
    _timer = Timer(delay, () async {
      if (!_owns || generation != _generation) return;
      try {
        await _start();
      } catch (e) {
        if (_owns && generation == _generation) _retry('listen_failed: $e');
      }
    });
  }

  void _retry(String reason) {
    if (!_continuous || _args['cancel_on_error'] == true) {
      _fail(reason, false);
      return;
    }
    final limit = _args['max_retries'] as int? ?? 4;
    if (_failures >= limit) {
      _fail('retry_limit_exceeded: $reason', false);
      return;
    }
    final ms = 250 << _failures.clamp(0, 4);
    _failures++;
    _emit('status', {
      'status': 'retrying',
      'reason': reason,
      'attempt': _failures,
      'delay_ms': ms,
      'restarting': true,
    });
    _restart(Duration(milliseconds: ms));
  }

  void _error(SpeechRecognitionError error) {
    if (!_active) return;
    final reason = error.errorMsg;
    if (const {
          'error_language_not_supported',
          'error_language_unavailable',
          'error_recognizer_not_available',
        }.contains(reason) &&
        _fallback(reason)) {
      return;
    }
    if (_continuous &&
        _args['cancel_on_error'] != true &&
        (!error.permanent ||
            const {
              'error_no_match',
              'error_speech_timeout',
              'error_busy',
              'error_network',
              'error_network_timeout',
              'error_server_disconnected',
            }.contains(reason))) {
      _retry(reason);
    } else {
      _fail(reason, error.permanent);
    }
  }

  void _status(String status) {
    if (!_active) return;
    if (status == 'listening' || status == 'done') _startup?.cancel();
    if (status != 'done') {
      _emit('status', {'status': status});
      return;
    }
    _timer?.cancel();
    if (!_final) {
      // Android can report done before the error.
      _timer = Timer(
        _stopping
            ? _finalWait + const Duration(milliseconds: 250)
            : const Duration(milliseconds: 100),
        () {
          if (_final) {
            _status('done');
          } else if (_continuous) {
            _retry('no_result');
          } else {
            _done();
          }
        },
      );
    } else if (_continuous) {
      _emit('status', {'status': 'done', 'restarting': true});
      _restart(Duration.zero);
    } else {
      _done();
    }
  }

  void _result(SpeechRecognitionResult result) {
    if (!_active || _final) return;
    _startup?.cancel();
    final words = result.recognizedWords;
    _final = result.finalResult && words.trim().isNotEmpty;
    if (_final) {
      _failures = 0;
      _timer?.cancel();
      _timer = Timer(
        _finalWait + const Duration(milliseconds: 250),
        () => _status('done'),
      );
    } else if (!_stopping) {
      _armIdle();
    }
    final transcript = _transcript.add(words, _final);
    _emit('result', {
      'text': _args['cumulative'] == true ? transcript : words,
      'segment': words,
      'transcript': transcript,
      'final': result.finalResult,
      'confidence': result.confidence,
      'alternates': result.alternates
          .map((a) => {'text': a.recognizedWords, 'confidence': a.confidence})
          .toList(),
    });
  }

  static Future<void> _listenNative(
    WeakReference<SttService> ref,
    int generation,
    SpeechListenOptions options,
  ) async {
    await _speech.listen(
      onResult: (result) {
        final service = ref.target;
        if (service != null && service._generation == generation) {
          service._result(result);
        }
      },
      onSoundLevelChange: (level) {
        final service = ref.target;
        if (service != null &&
            service._active &&
            service._generation == generation) {
          service._emit('sound_level', {'level': level});
        }
      },
      listenOptions: options,
    );
  }

  Future<void> _start() async {
    final generation = _generation;
    final a = _args;
    final locale = a['locale_id'] as String? ?? '';
    Duration? seconds(String key, [int fallback = 0]) {
      final value = a[key] as int? ?? fallback;
      return value > 0 ? Duration(seconds: value) : null;
    }

    await _serial(() async {
      if (!_owns || generation != _generation || _stopping) return;
      _active = true;
      _final = false;
      _idle = seconds(
        _device ? 'on_device_timeout_seconds' : 'cloud_timeout_seconds',
        15,
      );
      _armIdle();
      _startup?.cancel();
      _startup = Timer(const Duration(seconds: 5), () {
        if (!_owns || generation != _generation || !_active || _stopping) return;
        _emit('error', {'error': 'listen_not_confirmed', 'permanent': false});
        _emit('status', {'status': 'done'});
        unawaited(_cancel());
      });
      await _listenNative(
        WeakReference(this),
        generation,
        SpeechListenOptions(
          partialResults: a['partial_results'] as bool? ?? true,
          onDevice: _device,
          cancelOnError: a['cancel_on_error'] as bool? ?? false,
          sampleRate: a['sample_rate'] as int? ?? 0,
          listenMode: switch (a['listen_mode']) {
            'dictation' => ListenMode.dictation,
            'search' => ListenMode.search,
            _ => ListenMode.confirmation,
          },
          autoPunctuation: a['auto_punctuation'] as bool? ?? false,
          enableHapticFeedback: a['enable_haptic_feedback'] as bool? ?? false,
          localeId: locale.isEmpty ? null : locale,
          listenFor: seconds('listen_for_seconds'),
          pauseFor: seconds('pause_for_seconds'),
        ),
      );
    });
  }

  Future<String> _listen(Map<String, dynamic> args) async {
    if (_owner != null) return 'error:recognizer_busy';
    _owner = this;
    final generation = ++_generation;
    _args = args;
    _device = args['on_device'] == true;
    _stopping = false;
    _failures = 0;
    _transcript.reset(deduplicate: args['deduplicate'] != false);
    try {
      if (_device) {
        final status = await _model(
          'status',
          args['locale_id'] as String? ?? '',
        );
        if (!_owns || generation != _generation) return 'error:cancelled';
        if (!const {'installed', 'available'}.contains(status)) {
          if (args['fallback_to_online'] != true) {
            _release();
            return 'error:offline_model_$status';
          }
          _device = false;
          _emit('status', {'status': 'fallback', 'reason': status});
        }
      }
      await _start();
      return 'ok';
    } catch (e) {
      if (_owns && generation == _generation) {
        if (_fallback('listen_failed')) return 'ok';
        _release();
      }
      rethrow;
    }
  }

  Future<dynamic> _onMethod(String name, dynamic args) async {
    try {
      if (_disposed) return 'error:disposed';
      if (!_initialized &&
          const {
            'listen',
            'locales',
            'system_locale',
            'change_pause_for',
          }.contains(name)) {
        return 'error:not initialized - call initialize() first';
      }
      switch (name) {
        case 'initialize':
          _initialized =
              _speech.isAvailable ||
              await (_initializing ??= _initialize(args as Map? ?? {}));
          return _initialized.toString();
        case 'offline_status':
        case 'download_model':
          return await _model(
            name == 'offline_status' ? 'status' : 'download',
            args as String? ?? '',
          );
        case 'listen':
          return await _listen(Map<String, dynamic>.from(args as Map));
        case 'stop':
          if (!_owns || _stopping) return 'ok';
          _startup?.cancel();
          _stopping = true;
          if (!_active) {
            _done();
          } else {
            _timer?.cancel();
            _timer = Timer(
              _finalWait + const Duration(milliseconds: 250),
              _done,
            );
            await _serial(() => _speech.stop());
          }
          return 'ok';
        case 'cancel':
          await _cancel();
          return 'ok';
        case 'change_pause_for':
          if (!_owns || !_active) return 'error:not listening';
          _speech.changePauseFor(Duration(seconds: args as int));
          return 'ok';
        case 'locales':
          return jsonEncode(
            (await _speech.locales())
                .map((l) => {'id': l.localeId, 'name': l.name})
                .toList(),
          );
        case 'system_locale':
          final locale = await _speech.systemLocale();
          return jsonEncode({
            'id': locale?.localeId ?? '',
            'name': locale?.name ?? '',
          });
        case 'is_listening':
          return (_owns && _active && _speech.isListening).toString();
        case 'has_permission':
          return (await _speech.hasPermission).toString();
      }
      return null;
    } catch (e) {
      return 'error:$e';
    }
  }
}
