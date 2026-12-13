import 'dart:convert';

import 'package:flet/flet.dart';
import 'package:flet_stt/src/stt_service.dart';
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
    await notify('textRecognition', jsonEncode({
      'alternates': [{'recognizedWords': 'unfinished', 'confidence': 0.9}],
      'resultType': ResultType.partial.value,
    }));
    await tester.pump(const Duration(seconds: 1));
    expect(control.events['error'], isNull);
    await tester.pump(const Duration(seconds: 1));
    expect(control.events['error']!.single['error'], 'cloud_recognition_timeout');
    await tester.pump(const Duration(seconds: 3));
    expect(listens(), 4);
  });
}
