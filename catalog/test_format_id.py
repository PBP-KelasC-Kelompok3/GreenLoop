from django.test import SimpleTestCase

from .templatetags.format_id import keterangan_poin, lama_kirim, nilai_voucher


class FormatIdTests(SimpleTestCase):
    def test_nilai_voucher_hanya_melengkapi_angka_polos(self):
        for label, expected in (
            ('20000', 'Rp 20.000'), ('20.000', 'Rp 20.000'), ('Rp 10.000', 'Rp 10.000'),
            ('15%', '15%'), ('s.d. Rp 15.000', 's.d. Rp 15.000'), ('', ''),
        ):
            with self.subTest(label=label):
                self.assertEqual(nilai_voucher(label), expected)

    def test_keterangan_poin(self):
        self.assertEqual(keterangan_poin('Tukar voucher 20000'), 'Tukar voucher Rp 20.000')
        self.assertEqual(keterangan_poin('Tukar voucher 15%'), 'Tukar voucher 15%')
        self.assertEqual(keterangan_poin('Setoran limbah 20000'), 'Setoran limbah 20000')

    def test_lama_kirim(self):
        self.assertEqual(lama_kirim('2 day'), '2 hari')
        self.assertEqual(lama_kirim('1-3 days'), '1-3 hari')
        self.assertEqual(lama_kirim('2 hari'), '2 hari')
        self.assertEqual(lama_kirim(''), '')
