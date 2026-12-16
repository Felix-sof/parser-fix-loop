# Seslendirme metni (hedef: yaklaşık 2:45)

Süreler, iki beklemenin sessiz kısmı kurguda kesildikten sonrası için tahmindir. Ham kayıt
yaklaşık 3:30 sürer. Sayılar `run_demo.ps1` çıktısından alındı; çıktı değişirse metni de
değiştir.

| Süre | Ekranda | Metin |
|---|---|---|
| 0:00-0:16 | Açılış ekranı | Merhaba, ben Sanberk. Web siteleri değişince veri çeken kodlar bozulur. Bu sistem bozulmayı fark ediyor, düzeltiyor ve düzeltmeyi kendisi denetliyor. Ama asla kendi kendine merge etmiyor; yanlış bir düzeltme yayına girmesin diye son karar insanda. |
| 0:16-0:26 | ADIM 1, kırmızı test | Kayıtlı bir Hacker News sayfasında bir sınıf adını değiştirdim. Test kırmızı: parser bu sayfayı artık okuyamıyor. |
| 0:26-0:50 | ADIM 2, modelsiz deneme | Döngü hemen yapay zekâya gitmiyor. Önce modelsiz bir yöntem, kaybolan seçicinin yerine yeni bir aday arıyor ve testlerle deniyor. Böylece basit bozulmalar için token harcamıyorum. *(bekle)* Tek satırlık düzeltme, sıfır model çağrısı. |
| 0:50-1:05 | ADIM 2, "KAYITLI KOŞU" | Daha zor bir değişiklikte bu yöntem pes ediyor ve sıra LLM'e geliyor. Bu kısım kayıtlı bir koşu: model on çağrıda çözmüş, eşdeğer maliyeti yaklaşık üç sent. |
| 1:05-1:35 | ADIM 3, doğrulama | Düzeltenin "testler geçti" demesine güvenmiyorum. Kopya sıfırlanıyor, sadece parser yaması uygulanıyor ve testler baştan çalışıyor. Sonucu da JUnit raporundan okuyorum. *(bekle)* 168 test çalıştı, hepsi geçti. Atlanan dokuz test, bu kopyada olmayan gizli eval cevaplarını istiyor. |
| 1:35-1:45 | ADIM 4, guard: FAIL | Bu, elle yazdığım kötü bir yama. Sayfadan veri kopyalıyor ve testi kapatıyor. Guard ikisini de reddediyor. |
| 1:45-2:02 | ADIM 5, eval tablosu | On dokuz vakalık kayıtlı eval koşusunda önce modelsiz, sonra LLM yöntemi hepsini geçti. Yalnızca LLM on sekizde, modelsiz dokuzda kaldı. Üstelik yüzde kırk üç daha az model çağrısıyla. |
| 2:02-2:16 | ADIM 6, ledger | Her koşunun maliyeti kaydediliyor. Ücretsiz katman kullandığım için ödediğim para sıfır. Bu bozulmalar benim denemelerim; canlıda henüz gerçek bir bozulma çıkmadı. |
| 2:16-2:24 | Tarayıcı, PR #5 | Bu da döngünün aynı bozulma için açtığı PR. Kontroller geçmiş, ama merge kararı bende. |
| 2:24-2:45 | Tarayıcı, PR #5 | Scraping burada sadece test alanı. Asıl gösterdiğim şey, bir ajanın kendi işini bağımsız olarak doğrulaması, bütçe sınırları içinde çalışması ve son kararı insana bırakması. |
