import 'dart:convert';

import 'package:flet/flet.dart';
import 'package:flet_stt/src/stt_service.dart';
import 'package:flet_stt/src/transcript.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:speech_to_text/speech_recognition_result.dart';

class TestControl extends Fake implements Control {
  Future<dynamic> Function(String, dynamic)? listener;
  final events = <String, List<dynamic>>{};

  @override
  void addInvokeMethodListener(
    Future<dynamic> Function(String, dynamic) value,
  ) {
    listener = value;
  }

  @override
  void removeInvokeMethodListener(
    Future<dynamic> Function(String, dynamic) value,
  ) {
    if (listener == value) listener = null;
  }

  @override
  void triggerEvent(String name, [dynamic data]) {
    events.putIfAbsent(name, () => []).add(jsonDecode(data as String));
  }
}

void main() {
  testWidgets('permission recovery, results, stop, restart and cancellation', (
    tester,
  ) async {
    const channel = MethodChannel('plugin.csdcorp.com/speech_to_text');
    final calls = <MethodCall>[];
    var permitted = false;
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call);
      if (call.method == 'initialize' || call.method == 'has_permission') {
        return permitted;
      }
      return true;
    });
    final control = TestControl();
    final service = SttService(control: control)..init();
    addTearDown(() {
      service.dispose();
      messenger.setMockMethodCallHandler(channel, null);
    });
    Future<dynamic> invoke(String name, [dynamic args]) =>
        control.listener!(name, args);
    Future<void> notify(String name, dynamic value) =>
        messenger.handlePlatformMessage(
          channel.name,
          const StandardMethodCodec().encodeMethodCall(MethodCall(name, value)),
          (_) {},
        );
    int listens() => calls.where((call) => call.method == 'listen').length;
    final options = {
      'locale_id': 'ro_RO',
      'pause_for_seconds': 3,
      'cloud_timeout_seconds': 0,
      'continuous': true,
    };

    expect(await invoke('has_permission'), 'false');
    expect(await invoke('initialize'), 'false');
    expect(
      await invoke('listen', options),
      startsWith('error:not initialized'),
    );
    expect(listens(), 0);
    permitted = true;
    expect(await invoke('has_permission'), 'true');
    expect(await invoke('initialize'), 'true');
    expect(await invoke('listen', options), 'ok');
    final args =
        calls.lastWhere((call) => call.method == 'listen').arguments as Map;
    expect(args['localeId'], 'ro_RO');
    expect(args['pauseFor'], 3000);
    await notify('notifyStatus', 'listening');
    expect(await invoke('is_listening'), 'true');
    await notify(
      'textRecognition',
      jsonEncode({
        'alternates': [
          {'recognizedWords': 'test vocal', 'confidence': 0.9},
        ],
        'resultType': ResultType.partial.value,
      }),
    );
    expect(control.events['result']!.last['text'], 'test vocal');
    await notify(
      'textRecognition',
      jsonEncode({
        'alternates': [
          {'recognizedWords': 'test vocal final', 'confidence': 0.9},
        ],
        'resultType': ResultType.finalResult.value,
      }),
    );
    expect(control.events['result']!.last['final'], true);
    await notify('notifyStatus', 'done');
    await tester.pump(const Duration(milliseconds: 200));
    expect(listens(), 2);
    await notify('notifyStatus', 'listening');
    expect(await invoke('stop'), 'ok');
    expect(calls.any((call) => call.method == 'stop'), true);
    await notify('notifyStatus', 'done');
    await tester.pump(const Duration(seconds: 3));
    expect(listens(), 2);
    expect(await invoke('listen', options), 'ok');
    await notify('notifyStatus', 'listening');
    expect(listens(), 3);
    expect(await invoke('cancel'), 'ok');
    expect(calls.any((call) => call.method == 'cancel'), true);
    await notify('notifyStatus', 'done');
    await tester.pump(const Duration(seconds: 3));
    expect(listens(), 3);

    await invoke('listen', {...options, 'cloud_timeout_seconds': 2});
    await notify('notifyStatus', 'listening');
    await tester.pump(const Duration(milliseconds: 1500));
    await notify(
      'textRecognition',
      jsonEncode({
        'alternates': [
          {'recognizedWords': 'unfinished', 'confidence': 0.9},
        ],
        'resultType': ResultType.partial.value,
      }),
    );
    await tester.pump(const Duration(seconds: 1));
    expect(control.events['error'], isNull);
    await tester.pump(const Duration(seconds: 1));
    expect(
      control.events['error']!.single['error'],
      'cloud_recognition_timeout',
    );
    await tester.pump(const Duration(seconds: 3));
    expect(listens(), 4);
  });
  test('drafts, punctuation, overlap, reset and intentional repetition', () {
    final t = Transcript();
    expect(t.add('Mergem la', false), 'Mergem la');
    expect(t.add('Mergem la sală.', true), 'Mergem la sală.');
    expect(t.add('La sală', false), 'Mergem la sală.');
    expect(t.add('la sală mâine', true), 'Mergem la sală. mâine');
    expect(t.add('mâine', true), 'Mergem la sală. mâine');
    t.reset(deduplicate: false);
    t.add('da', true);
    expect(t.add('da', true), 'da da');
  });

  testWidgets('missing startup signal releases ownership even without idle timeout', (tester) async {
    final lab = Lab(tester)..model = 'unknown';
    addTearDown(lab.close);
    await lab.start();
    expect(await lab.call('listen', {'on_device': true}), 'error:offline_model_unknown');
    expect(lab.listens, 0);
    expect(await lab.call('listen', {'cloud_timeout_seconds': 0}), 'ok');
    await tester.pump(const Duration(seconds: 6));
    expect(lab.control.events['error']!.last['error'], 'listen_not_confirmed');
    expect(await lab.call('listen', {}), 'ok');
    await lab.call('cancel');
  });

  testWidgets('only the owner can stop, cancel or receive callbacks', (
    tester,
  ) async {
    final a = TestControl(), b = TestControl();
    final first = SttService(control: a)..init();
    final second = SttService(control: b)..init();
    final lab = Lab(tester);
    addTearDown(() {
      second.dispose();
      lab.close();
    });
    expect(await a.listener!('initialize', null), 'true');
    expect(await b.listener!('initialize', null), 'true');
    expect(await b.listener!('listen', {'session_id': 7}), 'ok');
    await lab.notify('notifyStatus', 'listening');
    expect(await a.listener!('listen', {}), 'error:recognizer_busy');
    expect(await a.listener!('is_listening', null), 'false');
    await a.listener!('stop', null);
    await a.listener!('cancel', null);
    first.dispose();
    expect(lab.calls.map((c) => c.method), isNot(contains('cancel')));
    expect(lab.calls.map((c) => c.method), isNot(contains('stop')));
    await lab.words('test');
    await lab.notify('notifyStatus', 'done');
    expect(a.events, isEmpty);
    expect(b.events['session']!.last['id'], 7);
    expect(b.events['result']!.single['text'], 'test');
    expect(b.events['status']!.last['status'], 'done');
  });

  testWidgets('offline checks, inactivity reset and one opt-in fallback', (
    tester,
  ) async {
    final lab = Lab(tester);
    addTearDown(lab.close);
    await lab.start();
    final opts = {'on_device': true, 'on_device_timeout_seconds': 1};
    lab.model = 'downloadable';
    expect(await lab.call('offline_status', 'ro_RO'), 'downloadable');
    expect(await lab.call('download_model', 'ro_RO'), 'requested');
    expect(await lab.call('listen', opts), 'error:offline_model_downloadable');
    expect(lab.listens, 0);
    await lab.call('listen', {...opts, 'fallback_to_online': true});
    expect(lab.device, false);
    await lab.call('cancel');
    lab.model = 'installed';
    await lab.call('listen', opts);
    await lab.notify('notifyStatus', 'listening');
    await tester.pump(const Duration(milliseconds: 800));
    await lab.words('salut', finalResult: false);
    await tester.pump(const Duration(milliseconds: 800));
    expect(lab.control.events['error'], isNull);
    await tester.pump(const Duration(milliseconds: 300));
    expect(lab.control.events['error']!.last['error'], 'on_device_timeout');
    expect(lab.listens, 2);
    await lab.call('listen', {
      ...opts,
      'cloud_timeout_seconds': 1,
      'fallback_to_online': true,
    });
    expect(lab.device, true);
    await tester.pump(const Duration(milliseconds: 1100));
    await tester.pump();
    expect(lab.device, false);
    expect(lab.listens, 4);
    await tester.pump(const Duration(seconds: 2));
    expect(lab.listens, 4);
    expect(
      lab.control.events['error']!.last['error'],
      'cloud_recognition_timeout',
    );
  });

  testWidgets('backoff, retry cap and cancellation during delay', (
    tester,
  ) async {
    final lab = Lab(tester);
    addTearDown(lab.close);
    await lab.start();
    final args = {'continuous': true, 'max_retries': 2};
    await lab.call('listen', args);
    for (final ms in [250, 500]) {
      final count = lab.listens;
      await lab.notify('notifyStatus', 'listening');
      await lab.notify('notifyStatus', 'doneNoResult');
      await lab.error('error_speech_timeout');
      await tester.pump(Duration(milliseconds: ms - 1));
      expect(lab.listens, count);
      await tester.pump(const Duration(milliseconds: 1));
      expect(lab.listens, count + 1);
    }
    await lab.notify('notifyStatus', 'listening');
    await lab.error('error_busy');
    await tester.pump(const Duration(seconds: 5));
    expect(lab.listens, 3);
    expect(
      lab.control.events['error']!.single['error'],
      contains('retry_limit'),
    );
    await lab.call('listen', args);
    await lab.notify('notifyStatus', 'listening');
    await lab.error('error_busy');
    await lab.call('cancel');
    await tester.pump(const Duration(seconds: 1));
    expect(lab.listens, 4);
  });

  testWidgets('cumulative finals, reset retries, permanent errors', (
    tester,
  ) async {
    final lab = Lab(tester);
    addTearDown(lab.close);
    await lab.start();
    await lab.call('listen', {
      'continuous': true,
      'cumulative': true,
      'max_retries': 1,
    });
    for (final text in ['la mare', 'La mare azi']) {
      await lab.notify('notifyStatus', 'listening');
      await lab.error('error_no_match');
      await tester.pump(const Duration(milliseconds: 251));
      await lab.notify('notifyStatus', 'listening');
      await lab.words(text);
      await lab.notify('notifyStatus', 'done');
      await tester.pump(const Duration(milliseconds: 1));
    }
    expect(lab.control.events['result']!.last['text'], 'la mare azi');
    expect(lab.control.events['result']!.last['segment'], 'La mare azi');
    await lab.notify('notifyStatus', 'listening');
    await lab.error('error_permission');
    await tester.pump(const Duration(seconds: 4));
    expect(lab.listens, 5);
    expect(lab.control.events['error']!.single['permanent'], true);
  });
  testWidgets('stop waits for a delayed final without restarting', (
    tester,
  ) async {
    final lab = Lab(tester);
    addTearDown(lab.close);
    await lab.start();
    await lab.call('listen', {'continuous': true});
    await lab.notify('notifyStatus', 'listening');
    await lab.words('test', finalResult: false);
    await lab.call('stop');
    await lab.notify('notifyStatus', 'doneNoResult');
    await tester.pump(const Duration(milliseconds: 350));
    await lab.words('test complet');
    await tester.pump(const Duration(seconds: 3));
    expect(lab.listens, 1);
    expect(lab.control.events['result']!.last['text'], 'test complet');
    expect(lab.control.events['status']!.last['restarting'], false);
  });

  testWidgets('late offline error switches once and respects opt-out', (
    tester,
  ) async {
    final lab = Lab(tester);
    addTearDown(lab.close);
    await lab.start();
    for (final allow in [true, false]) {
      await lab.call('listen', {
        'on_device': true,
        'fallback_to_online': allow,
      });
      await lab.notify('notifyStatus', 'listening');
      await lab.notify('notifyStatus', 'doneNoResult');
      await lab.error('error_language_unavailable');
      await tester.pump(const Duration(milliseconds: 200));
      expect(lab.device, !allow);
      await lab.call('cancel');
    }
    expect(lab.listens, 3);
    expect(lab.control.events['error']!.length, 1);
  });
}

class Lab {
  final WidgetTester tester;
  final control = TestControl();
  late final SttService service;
  final calls = <MethodCall>[];
  static const speech = MethodChannel('plugin.csdcorp.com/speech_to_text');
  static const offline = MethodChannel('flet_stt/offline');
  String model = 'installed';

  Lab(this.tester) {
    service = SttService(control: control)..init();
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(speech, (
      call,
    ) async {
      calls.add(call);
      return true;
    });
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      offline,
      (call) async => call.method == 'download' ? 'requested' : model,
    );
  }
  void close() {
    service.dispose();
    for (final channel in [speech, offline]) {
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        channel,
        null,
      );
    }
  }

  int get listens => calls.where((c) => c.method == 'listen').length;
  bool get device =>
      calls.lastWhere((c) => c.method == 'listen').arguments['onDevice'];
  Future<dynamic> call(String name, [dynamic args]) =>
      control.listener!(name, args);
  Future<void> start() async {
    expect(await call('initialize'), 'true');
  }

  Future<void> notify(String method, dynamic arg) =>
      tester.binding.defaultBinaryMessenger.handlePlatformMessage(
        speech.name,
        const StandardMethodCodec().encodeMethodCall(MethodCall(method, arg)),
        (_) {},
      );
  Future<void> error(String reason) => notify(
    'notifyError',
    jsonEncode({'errorMsg': reason, 'permanent': true}),
  );
  Future<void> words(String text, {bool finalResult = true}) => notify(
    'textRecognition',
    jsonEncode({
      'alternates': [
        {'recognizedWords': text, 'confidence': 0.9},
      ],
      'resultType':
          (finalResult ? ResultType.finalResult : ResultType.partial).value,
    }),
  );
}
