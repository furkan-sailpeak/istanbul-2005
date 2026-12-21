# İstanbul restoranları, 2005 → 2027

2005 tarihli *İstanbul Kullanma Kılavuzu*'ndaki restoranların bugünkü durumunu gösteren harita.

## Çalıştırma

    python3 server.py

- Harita: http://localhost:8005
- Yönetim: http://localhost:8005/admin

Python 3.10 veya üstü yeterli, ek paket gerekmez. `.env` dosyasında iki satır olmalı:

    GOOGLE_PLACES_API_KEY=...
    ADMIN_PASSWORD=...

## Dosyalar

| Yol | İçerik |
|---|---|
| `server.py` | Sunucu: harita, bildirimler, puanlar, yönetim |
| `web/` | Sayfalar, kapak ve il sınırı (© OpenStreetMap katkıcıları, ODbL) |
| `data/places.json` | 598 mekân. `_` ile başlayan alanlar yalnızca yönetim panelinde görünür, `_gid` Google kayıt numarasıdır |
| `data/kaynak.json` | Kaynakça penceresi, boş alanlar gösterilmez |
| `data/app.db` | Bildirimler ve puanlar. Yedeği alınmalı, repoya girmez |
| `arsiv/` | Repoda yok, yalnızca yerelde. Uygulamanın kullanmadığı kaynaklar: kitabın taraması ve metni, tüm mekânların tablosu (`venues.csv`, kafe ve barlar dahil), durum kontrolü (`status.csv`) |

Bir mekânı elle düzeltmek için `data/places.json` dosyasını değiştirip sunucuyu yeniden başlat.
Durumlar Aralık 2026'da kontrol edildi. Google, koordinatlarının uzun süre saklanmasına izin vermez (yaklaşık 30 gün).
