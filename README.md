# İstanbul restoranları, 2005 → 2027

<img src="web/kapak.jpg" alt="İstanbul Kullanma Kılavuzu 1/2005 kapağı" width="200" align="right">

2005 tarihli *İstanbul Kullanma Kılavuzu*'ndaki 598 restoran kaydı bugün ne durumda? Açık, taşınmış, isim değiştirmiş ve kapanmış yerleri gösteren harita. Ziyaretçiler puan verebilir ve bilgi gönderebilir, bilgiler yönetici onayından sonra yayımlanır.

## Çalıştırma

Python 3.10+ yeterli, ek paket gerekmez. `.env` dosyası oluştur:

    GOOGLE_PLACES_API_KEY=...
    ADMIN_PASSWORD=...

Sonra:

    python3 server.py

Harita http://localhost:8005, yönetim http://localhost:8005/admin adresinde açılır.

## Lisans

Kod [MIT](LICENSE) lisanslıdır. Lisans şunları kapsamaz: kitabın kapağı ve tanıtım yazıları (hakları sahiplerine aittir), Google Haritalar verileri ve il sınırı (© OpenStreetMap katkıcıları, ODbL).
