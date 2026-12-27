# Upgrade APK prbot (update tanpa hapus aplikasi lama)
- applicationId TETAP: id.cerminretak.prbot (jangan pernah ganti)
- Signing keystore TETAP: ~/workspace/prsocial-tumbal/apk-signing/release.keystore (alias prbot)
  SHA256: 4D:8A:CF:3D:85:5A:10:70:65:3D:2F:0D:86:8A:4F:48:66:EB:D4:71:C3:7C:1D:08:06:8A:7E:67:D8:C8:1D:EE
  Password: ~/workspace/prsocial-tumbal/apk-signing/keystore-password.txt (jangan commit/share)
  GitHub secret KEYSTORE_B64 + KEYSTORE_PASSWORD di Bangajay20001/prbot-apk
- Tiap upgrade: versionCode NAIK (1 -> 2 -> 3...), versionName naik, build, kirim APK.
  Ajayy install menimpa aplikasi lama, config/data di storage privat tetap aman.
- Kalau applicationId/keystore berubah, Android menolak update / harus hapus dulu. Dilarang.
