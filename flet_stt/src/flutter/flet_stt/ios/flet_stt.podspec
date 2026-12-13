Pod::Spec.new do |s|
  s.name = 'flet_stt'
  s.version = '0.3.0'
  s.summary = 'Native speech recognition for Flet'
  s.homepage = 'https://github.com/alex-stoica/flet-stt'
  s.license = { :type => 'MIT' }
  s.author = 'Alex Stoica'
  s.source = { :path => '.' }
  s.source_files = 'flet_stt/Sources/flet_stt/*.swift'
  s.dependency 'Flutter'
  s.framework = 'Speech'
  s.platform = :ios, '13.0'
  s.swift_version = '5.0'
end
