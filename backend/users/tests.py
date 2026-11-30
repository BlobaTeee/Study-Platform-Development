from django.test import SimpleTestCase
from rest_framework.test import APIRequestFactory

from .authentication import SupabaseJWTAuthentication


class SupabaseJWTAuthenticationTests(SimpleTestCase):
    def test_provides_authenticate_header(self):
        request = APIRequestFactory().get('/api/notebooks/notebooks/')
        header = SupabaseJWTAuthentication().authenticate_header(request)
        self.assertTrue(header, 'authenticate_header must be truthy so DRF returns 401')
        self.assertEqual(header.split()[0], 'Bearer')
