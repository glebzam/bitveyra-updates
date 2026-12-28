using System;
using System.Collections.Generic;
using System.Globalization;

namespace BitVeyra {
// Translations. The key is the Russian text; the languages are the same as in the console menu.
public static class T {
    public static readonly string[] Codes = { "ru", "en", "pl", "de" }, Names = { "Русский", "English", "Polski", "Deutsch" };
    public static int Current = 0;

    public static string R(string key) {
        string[] row;
        return Current > 0 && Table.TryGetValue(key, out row) ? row[Current - 1] : key;
    }
    public static int Index(string code) { return Array.IndexOf(Codes, code); }
    // Language of Windows, English when there is no translation.
    public static int System() { int i = Index(CultureInfo.CurrentUICulture.TwoLetterISOLanguageName); return i < 0 ? 1 : i; }

    public static readonly Dictionary<string, string[]> Table = new Dictionary<string, string[]>();
    static void Add(string ru, string en, string pl, string de) { Table.Add(ru, new[] { en, pl, de }); }
    static T() {
        // Steps and buttons
        Add("Карта", "Storage", "Karta", "Speicherkarte");
        Add("Пароль", "Password", "Hasło", "Passwort");
        Add("Интернет", "Internet", "Internet", "Internet");
        Add("Проверка", "Review", "Podsumowanie", "Überprüfen");
        Add("Запись", "Writing", "Zapis", "Schreiben");
        Add("Готово", "Done", "Gotowe", "Fertig");
        Add("Далее", "Next", "Dalej", "Weiter");
        Add("Назад", "Back", "Wstecz", "Zurück");
        Add("Записать", "Write", "Zapisz", "Schreiben");
        Add("Остановить", "Stop", "Zatrzymaj", "Anhalten");
        Add("Отмена", "Cancel", "Anuluj", "Abbrechen");
        Add("Закрыть", "Close", "Zamknij", "Schließen");
        Add("Ещё одна карта", "Another card", "Kolejna karta", "Weitere Karte");
        Add("Обновить", "Refresh", "Odśwież", "Aktualisieren");
        // Card
        Add("Выберите карту памяти", "Select your storage card", "Wybierz kartę pamięci", "Speicherkarte auswählen");
        Add("Карта microSD от 8 ГБ. Всё, что на ней есть, будет удалено.", "A microSD card of 8 GB or more. Everything on it will be erased.", "Karta microSD od 8 GB. Wszystko, co na niej jest, zostanie usunięte.", "Eine microSD-Karte ab 8 GB. Alles darauf wird gelöscht.");
        Add("Вставьте карту microSD в компьютер", "Insert a microSD card into the computer", "Włóż kartę microSD do komputera", "microSD-Karte in den Computer einlegen");
        Add("Внутренние диски и диск с Windows здесь не показываются.", "Internal drives and the Windows drive are never shown here.", "Dyski wewnętrzne i dysk z Windows nie są tu pokazywane.", "Interne Laufwerke und das Windows-Laufwerk werden hier nicht angezeigt.");
        Add("Подключено несколько носителей. Проверьте, что выбрали карту, а не флешку с файлами.", "Several drives are connected. Make sure you select the card, not a USB stick with your files.", "Podłączono kilka nośników. Upewnij się, że wybierasz kartę, a nie pendrive z plikami.", "Mehrere Datenträger sind angeschlossen. Achten Sie darauf, die Karte auszuwählen und nicht einen USB-Stick mit Dateien.");
        Add("Выберите карту в списке.", "Select a card in the list.", "Wybierz kartę z listy.", "Wählen Sie eine Karte in der Liste aus.");
        Add("Карта памяти", "Memory card", "Karta pamięci", "Speicherkarte");
        Add("ГБ", "GB", "GB", "GB");
        Add("Windows не видит на ней файлов", "Windows sees no files on it", "Windows nie widzi na niej plików", "Windows findet darauf keine Dateien");
        Add("Карту извлекли. Вставьте её или выберите другую.", "The card was removed. Insert it again or select another one.", "Karta została wyjęta. Włóż ją ponownie lub wybierz inną.", "Die Karte wurde entfernt. Legen Sie sie wieder ein oder wählen Sie eine andere.");
        // Password
        Add("Придумайте пароль администратора", "Choose an administrator password", "Ustaw hasło administratora", "Administratorpasswort festlegen");
        Add("Он нужен для настройки системы, для игр он не понадобится. Запишите его: восстановить пароль нельзя.", "It is for managing the system; you do not need it to play. Write it down: it cannot be recovered.", "Służy do zarządzania systemem, do gier nie jest potrzebne. Zapisz je: hasła nie da się odzyskać.", "Es dient zur Verwaltung des Systems, zum Spielen wird es nicht gebraucht. Notieren Sie es: Es kann nicht wiederhergestellt werden.");
        Add("Пароль, не короче 8 символов", "Password, at least 8 characters", "Hasło, co najmniej 8 znaków", "Passwort, mindestens 8 Zeichen");
        Add("Повторите пароль", "Repeat the password", "Powtórz hasło", "Passwort wiederholen");
        Add("Показать пароль", "Show password", "Pokaż hasło", "Passwort anzeigen");
        Add("Пароли не совпадают.", "The passwords do not match.", "Hasła nie są takie same.", "Die Passwörter stimmen nicht überein.");
        // Internet
        Add("Подключите консоль к интернету", "Connect the console to the internet", "Połącz konsolę z internetem", "Konsole mit dem Internet verbinden");
        Add("При первом включении консоль скачает эмуляторы и другие части системы.", "On first start the console downloads the emulators and other parts of the system.", "Przy pierwszym uruchomieniu konsola pobierze emulatory i inne części systemu.", "Beim ersten Start lädt die Konsole die Emulatoren und weitere Teile des Systems herunter.");
        Add("Wi-Fi, сеть 2,4 ГГц", "Wi-Fi, 2.4 GHz network", "Wi-Fi, sieć 2,4 GHz", "WLAN, 2,4-GHz-Netz");
        Add("Сетевой кабель", "Network cable", "Kabel sieciowy", "Netzwerkkabel");
        Add("Название сети", "Network name", "Nazwa sieci", "Netzwerkname");
        Add("Пароль Wi-Fi", "Wi-Fi password", "Hasło Wi-Fi", "WLAN-Passwort");
        Add("Код страны", "Country code", "Kod kraju", "Ländercode");
        // Review and confirmation
        Add("Проверьте перед записью", "Review before writing", "Sprawdź przed zapisem", "Vor dem Schreiben überprüfen");
        Add("Приложение скачает систему (около 600 МБ), запишет и проверит карту.", "The app will download the system (about 600 MB), then write and verify the card.", "Aplikacja pobierze system (około 600 MB), zapisze i sprawdzi kartę.", "Die App lädt das System herunter (etwa 600 MB), schreibt und prüft die Karte.");
        Add("Консоль", "Console", "Konsola", "Konsole");
        Add("Система", "System", "System", "System");
        Add("Стереть карту?", "Erase the card?", "Wymazać kartę?", "Karte löschen?");
        Add("С этой карты будет удалено всё", "Everything on this card will be erased", "Wszystko na tej karcie zostanie usunięte", "Alles auf dieser Karte wird gelöscht");
        Add("Если это флешка или карта с нужными файлами, нажмите «Отмена».", "If this is a USB stick or a card with files you need, press Cancel.", "Jeśli to pendrive lub karta z potrzebnymi plikami, naciśnij „Anuluj”.", "Wenn dies ein USB-Stick oder eine Karte mit wichtigen Dateien ist, klicken Sie auf „Abbrechen“.");
        Add("Это нужная карта, данные на ней можно стереть", "This is the right card, its data can be erased", "To właściwa karta, dane na niej można usunąć", "Dies ist die richtige Karte, die Daten dürfen gelöscht werden");
        Add("Стереть и записать", "Erase and write", "Wymaż i zapisz", "Löschen und schreiben");
        // Writing
        Add("Записываю BitVeyra OS", "Writing BitVeyra OS", "Zapisuję BitVeyra OS", "BitVeyra OS wird geschrieben");
        Add("Не вынимайте карту и не выключайте компьютер.", "Do not remove the card or turn off the computer.", "Nie wyjmuj karty i nie wyłączaj komputera.", "Entfernen Sie die Karte nicht und schalten Sie den Computer nicht aus.");
        Add("Ищу свежую систему", "Looking for the latest system", "Szukam najnowszego systemu", "Neuestes System wird gesucht");
        Add("Скачиваю систему", "Downloading the system", "Pobieram system", "System wird heruntergeladen");
        Add("Записываю карту", "Writing the card", "Zapisuję kartę", "Karte wird geschrieben");
        Add("Проверяю карту", "Verifying the card", "Sprawdzam kartę", "Karte wird geprüft");
        Add("Настраиваю BitVeyra OS", "Setting up BitVeyra OS", "Konfiguruję BitVeyra OS", "BitVeyra OS wird eingerichtet");
        Add("Осталось меньше минуты", "Less than a minute left", "Pozostała mniej niż minuta", "Weniger als eine Minute verbleibend");
        Add("Осталось примерно {0} мин", "About {0} min left", "Pozostało około {0} min", "Noch etwa {0} Min.");
        Add("Остановить? Если запись уже началась, карта останется пустой.", "Stop? If writing has already begun, the card will be left empty.", "Zatrzymać? Jeśli zapis już się zaczął, karta pozostanie pusta.", "Anhalten? Wenn das Schreiben schon begonnen hat, bleibt die Karte leer.");
        Add("Останавливаю…", "Stopping…", "Zatrzymuję…", "Wird angehalten …");
        Add("Остановлено.", "Stopped.", "Zatrzymano.", "Angehalten.");
        // Done
        Add("Карта готова!", "The card is ready!", "Karta jest gotowa!", "Die Karte ist fertig!");
        Add("Выньте карту из компьютера.", "Remove the card from the computer.", "Wyjmij kartę z komputera.", "Nehmen Sie die Karte aus dem Computer.");
        Add("Извлеките карту через значок в трее.", "Eject the card using the tray icon, then remove it.", "Wysuń kartę za pomocą ikony w zasobniku.", "Werfen Sie die Karte über das Symbol im Infobereich aus.");
        Add("Вставьте её в Raspberry Pi и включите питание.", "Insert it into the Raspberry Pi and turn on the power.", "Włóż ją do Raspberry Pi i włącz zasilanie.", "Stecken Sie sie in den Raspberry Pi und schalten Sie ihn ein.");
        Add("Дождитесь меню. Первая установка идёт сама и занимает несколько десятков минут. Не выключайте консоль.", "Wait for the menu. The first setup runs by itself and takes several tens of minutes. Do not turn off the console.", "Poczekaj na menu. Pierwsza instalacja przebiega sama i trwa kilkadziesiąt minut. Nie wyłączaj konsoli.", "Warten Sie auf das Menü. Die Ersteinrichtung läuft von selbst und dauert oft länger als eine halbe Stunde. Schalten Sie die Konsole nicht aus.");
        // Problems
        Add("BitVeyra Imager уже открыт.", "BitVeyra Imager is already open.", "BitVeyra Imager jest już otwarty.", "BitVeyra Imager ist bereits geöffnet.");
        Add("Пароль администратора: не короче 8 символов.", "Administrator password: at least 8 characters.", "Hasło administratora: co najmniej 8 znaków.", "Administratorpasswort: mindestens 8 Zeichen.");
        Add("Введите название сети Wi-Fi (до 32 байт).", "Enter the Wi-Fi network name (up to 32 bytes).", "Wpisz nazwę sieci Wi-Fi (do 32 bajtów).", "Geben Sie den WLAN-Namen ein (bis zu 32 Byte).");
        Add("Пароль Wi-Fi: от 8 до 63 латинских букв, цифр и знаков.", "Wi-Fi password: 8 to 63 Latin letters, digits and symbols.", "Hasło Wi-Fi: od 8 do 63 liter łacińskich, cyfr i znaków.", "WLAN-Passwort: 8 bis 63 lateinische Buchstaben, Ziffern und Zeichen.");
        Add("Код страны: две латинские буквы, например PL.", "Country code: two Latin letters, for example PL.", "Kod kraju: dwie litery łacińskie, na przykład PL.", "Ländercode: zwei lateinische Buchstaben, zum Beispiel PL.");
        Add("Windows не даёт открыть карту. Закройте окна с её файлами и попробуйте снова.", "Windows cannot open the card. Close windows showing its files and try again.", "Windows nie pozwala otworzyć karty. Zamknij okna z jej plikami i spróbuj ponownie.", "Windows kann die Karte nicht öffnen. Schließen Sie Fenster mit ihren Dateien und versuchen Sie es erneut.");
        Add("Windows не даёт открыть карту. Проверьте, не включена ли на адаптере защита от записи (Lock).", "Windows cannot open the card. Check the write protection switch (Lock) on the adapter.", "Windows nie pozwala otworzyć karty. Sprawdź blokadę zapisu (Lock) na adapterze.", "Windows kann die Karte nicht öffnen. Prüfen Sie den Schreibschutzschalter (Lock) am Adapter.");
        Add("Windows не отпускает карту. Извлеките её, вставьте снова и повторите.", "Windows does not release the card. Remove it, insert it again and retry.", "Windows nie zwalnia karty. Wyjmij ją, włóż ponownie i powtórz.", "Windows gibt die Karte nicht frei. Entfernen Sie sie, legen Sie sie wieder ein und wiederholen Sie den Vorgang.");
        Add("Windows не сообщает, где находится системный диск. Запись отключена.", "Windows does not report where the system drive is. Writing is disabled.", "Windows nie podaje, gdzie jest dysk systemowy. Zapis jest wyłączony.", "Windows meldet nicht, wo sich das Systemlaufwerk befindet. Das Schreiben ist deaktiviert.");
        Add("Для распаковки нужно слишком много памяти.", "Unpacking needs too much memory.", "Rozpakowanie wymaga zbyt dużo pamięci.", "Das Entpacken benötigt zu viel Arbeitsspeicher.");
        Add("Записанная система не распознана. Нужна новая версия BitVeyra Imager.", "The written system was not recognized. A newer BitVeyra Imager is needed.", "Nie rozpoznano zapisanego systemu. Potrzebna jest nowsza wersja BitVeyra Imager.", "Das geschriebene System wurde nicht erkannt. Eine neuere Version von BitVeyra Imager ist nötig.");
        Add("Карта занята другой программой. Закройте окна с её файлами и попробуйте снова.", "Another program is using the card. Close windows showing its files and try again.", "Karty używa inny program. Zamknij okna z jej plikami i spróbuj ponownie.", "Ein anderes Programm verwendet die Karte. Schließen Sie Fenster mit ihren Dateien und versuchen Sie es erneut.");
        Add("Карта защищена от записи. Сдвиньте переключатель Lock на адаптере.", "The card is write-protected. Slide the Lock switch on the adapter.", "Karta jest chroniona przed zapisem. Przesuń przełącznik Lock na adapterze.", "Die Karte ist schreibgeschützt. Verschieben Sie den Lock-Schalter am Adapter.");
        Add("Карта изменилась. Выберите её ещё раз.", "The card has changed. Select it again.", "Karta się zmieniła. Wybierz ją ponownie.", "Die Karte hat sich geändert. Wählen Sie sie erneut aus.");
        Add("Карта слишком мала.", "The card is too small.", "Karta jest za mała.", "Die Karte ist zu klein.");
        Add("Карта сохранила данные с ошибкой. Попробуйте другую карту или другой картридер.", "The card stored the data with errors. Try another card or another card reader.", "Karta zapisała dane z błędami. Spróbuj innej karty lub innego czytnika.", "Die Karte hat die Daten fehlerhaft gespeichert. Versuchen Sie eine andere Karte oder ein anderes Lesegerät.");
        Add("Карта сохранила данные с ошибкой. Попробуйте другую карту.", "The card stored the data with errors. Try another card.", "Karta zapisała dane z błędami. Spróbuj innej karty.", "Die Karte hat die Daten fehlerhaft gespeichert. Versuchen Sie eine andere Karte.");
        Add("Карта сохранила настройки с ошибкой. Попробуйте другую карту.", "The card stored the settings with errors. Try another card.", "Karta zapisała ustawienia z błędami. Spróbuj innej karty.", "Die Karte hat die Einstellungen fehlerhaft gespeichert. Versuchen Sie eine andere Karte.");
        Add("На компьютере закончилось место.", "The computer has run out of disk space.", "Na komputerze zabrakło miejsca.", "Auf dem Computer ist kein Speicherplatz mehr frei.");
        Add("На компьютере мало места: для загрузки системы нужен 1 ГБ.", "Not enough disk space: 1 GB is needed to download the system.", "Za mało miejsca na komputerze: do pobrania systemu potrzeba 1 GB.", "Zu wenig Speicherplatz: Für den Download des Systems wird 1 GB benötigt.");
        Add("Не удалось скачать систему. Проверьте интернет и нажмите кнопку ещё раз: загрузка продолжится с того же места.", "Could not download the system. Check the internet and press the button again: the download will continue where it stopped.", "Nie udało się pobrać systemu. Sprawdź internet i naciśnij przycisk ponownie: pobieranie zostanie wznowione.", "Das System konnte nicht heruntergeladen werden. Prüfen Sie das Internet und klicken Sie erneut: Der Download wird fortgesetzt.");
        Add("Неизвестный способ сжатия файла системы.", "Unknown compression of the system file.", "Nieznana kompresja pliku systemu.", "Unbekannte Komprimierung der Systemdatei.");
        Add("Повреждён встроенный загрузчик.", "The built-in installer is damaged.", "Wbudowany instalator jest uszkodzony.", "Das eingebaute Installationsprogramm ist beschädigt.");
        Add("Связь с картой прервалась. Вставьте её снова и повторите запись.", "The connection to the card was lost. Insert it again and repeat.", "Utracono połączenie z kartą. Włóż ją ponownie i powtórz zapis.", "Die Verbindung zur Karte wurde unterbrochen. Legen Sie sie erneut ein und wiederholen Sie das Schreiben.");
        Add("Соединение прервалось.", "The connection was interrupted.", "Połączenie zostało przerwane.", "Die Verbindung wurde unterbrochen.");
        Add("Файл системы повреждён.", "The system file is damaged.", "Plik systemu jest uszkodzony.", "Die Systemdatei ist beschädigt.");
        Add("Файл системы скачался с ошибкой. Нажмите кнопку ещё раз, он скачается заново.", "The system file was downloaded with errors. Press the button again to download it anew.", "Plik systemu pobrał się z błędami. Naciśnij przycisk ponownie, aby pobrać go od nowa.", "Die Systemdatei wurde fehlerhaft heruntergeladen. Klicken Sie erneut, um sie neu herunterzuladen.");
    }
}
}
