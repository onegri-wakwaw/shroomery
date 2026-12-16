from django.urls import path

from . import views


urlpatterns = [
    path("", views.dashboard, name="finance-dashboard"),
    path("coa/", views.accounts, name="finance-accounts"),
    path("coa/<int:account_id>/edit/", views.account_edit, name="finance-account-edit"),
    path("jurnal/", views.journal_list, name="finance-journals"),
    path("jurnal/baru/", views.journal_create, name="finance-journal-create"),
    path("jurnal/<int:entry_id>/", views.journal_detail, name="finance-journal-detail"),
    path("jurnal/<int:entry_id>/posting/", views.journal_post, name="finance-journal-post"),
    path("jurnal/<int:entry_id>/pembalik/", views.journal_reverse, name="finance-journal-reverse"),
    path("saldo-awal/", views.opening, name="finance-opening"),
    path("saldo-awal/baru/", views.opening_create, name="finance-opening-create"),
    path("saldo-awal/<int:entry_id>/setujui/", views.opening_approve, name="finance-opening-approve"),
    path("saldo-awal/<int:entry_id>/posting/", views.opening_post, name="finance-opening-post"),
    path("saldo-awal/<int:entry_id>/kunci/", views.opening_lock, name="finance-opening-lock"),
    path("saldo-awal/<int:entry_id>/hapus/", views.opening_delete, name="finance-opening-delete"),
    path("laporan/neraca-saldo/", views.report_trial_balance, name="finance-report-trial"),
    path("laporan/laba-rugi/", views.report_income, name="finance-report-income"),
    path("laporan/neraca/", views.report_balance_sheet, name="finance-report-balance"),
    path("laporan/buku-besar/", views.report_ledger, name="finance-report-ledger"),
]
