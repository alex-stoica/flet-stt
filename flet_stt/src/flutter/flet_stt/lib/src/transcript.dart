class Transcript {
  String _committed = '';
  bool _deduplicate = true;
  List<String> _tail = const [];
  static final _spaces = RegExp(r'\s+');
  static final _edges = RegExp(r'^[.,!?;:…]+|[.,!?;:…]+$');

  void reset({required bool deduplicate}) {
    _committed = '';
    _deduplicate = deduplicate;
    _tail = const [];
  }

  String add(String words, bool finalResult) {
    var next = words.trim();
    if (next.isEmpty) return _committed;
    if (_deduplicate && _committed.isNotEmpty) {
      final left = _tail;
      final right = next.split(_spaces);
      String key(String word) => word.toLowerCase().replaceAll(_edges, '');
      for (var n = right.length.clamp(1, left.length); n > 0; n--) {
        if (n == 1 && right.length > 1 && left.length > 1) break;
        var match = true;
        for (var i = 0; i < n; i++) {
          if (key(left[left.length - n + i]) != key(right[i])) {
            match = false;
            break;
          }
        }
        if (match) {
          next = right.skip(n).join(' ');
          break;
        }
      }
    }
    final text = next.isEmpty
        ? _committed
        : _committed.isEmpty || RegExp(r'^[.,!?;:…]').hasMatch(next)
        ? '$_committed$next'
        : '$_committed $next';
    if (finalResult) {
      _committed = text;
      if (_deduplicate && next.isNotEmpty) {
        final words = [..._tail, ...next.split(_spaces)];
        _tail = words.length > 24 ? words.sublist(words.length - 24) : words;
      }
    }
    return text;
  }
}
