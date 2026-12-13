# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
from django.urls import path

from . import pdf_views as views

app_name = 'pdf_reports'

urlpatterns = [
    path('my/pdf-reports/', views.my_pdf_home, name='my_home'),
    path('my/pdf-reports/history/', views.my_pdf_history, name='my_history'),
    path('my/pdf-reports/weeks/<int:period_id>/', views.my_pdf_week, name='my_week'),
    path('my/pdf-reports/weeks/<int:period_id>/submit/', views.submit_pdf, name='submit'),
    path('manage/pdf-reports/', views.manage_pdf_home, name='manage_home'),
    path('manage/pdf-reports/weeks/<int:period_id>/', views.manage_pdf_week, name='manage_week'),
    path('manage/pdf-reports/members/<int:user_id>/', views.member_pdf_history, name='member_history'),
    path('pdf-reports/versions/<int:version_id>/reader/', views.read_pdf, name='reader'),
    path('pdf-reports/versions/<int:version_id>/preview/', views.preview_pdf, name='preview'),
    path('pdf-reports/versions/<int:version_id>/download/', views.download_pdf, name='download'),
    path('manage/pdf-reports/weeks/<int:period_id>/zip/', views.create_pdf_zip, name='zip_create'),
    path('manage/pdf-reports/zip/<int:job_id>/', views.pdf_zip_job, name='zip_job'),
    path('manage/pdf-reports/zip/<int:job_id>/download/', views.download_pdf_zip, name='zip_download'),
]
