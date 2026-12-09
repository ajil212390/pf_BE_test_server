from rest_framework import serializers
from .models import Commitment, Products, Productcategory, Productunit, Company, Companycategory
from .models import EndUser  # add EndUser to the existing import line

class EndUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = EndUser
        fields = '__all__'
class ProductCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Productcategory
        fields = '__all__'

class ProductUnitSerializer(serializers.ModelSerializer):
    class Meta:
        model = Productunit
        fields = '__all__'

class CompanyCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Companycategory
        fields = '__all__'

from django.conf import settings
from drf_spectacular.utils import extend_schema_serializer, OpenApiExample


def build_company_logo_url(company, request=None):
    """Build an absolute URL for Company.companylogopath when present."""
    if not company:
        return None
    raw_path = getattr(company, 'companylogopath', None)
    if not raw_path:
        return None
    path = str(raw_path).strip()
    if not path:
        return None
    if path.startswith('http://') or path.startswith('https://'):
        return path
    clean_path = path.lstrip('/')
    relative_url = f"{settings.MEDIA_URL}{clean_path}"
    if request is not None:
        return request.build_absolute_uri(relative_url)
    return relative_url


@extend_schema_serializer(
    examples=[
        OpenApiExample(
            'Company Example',
            value={
                "companyname": "Acme Corp",
                "companyphonenumber": 9876543210,
                "companylocation": "New York",
                "companyaddress": "123 Business St",
                "categoryid": 1
            }
        )
    ]
)
class CompanySerializer(serializers.ModelSerializer):
    companylogourl = serializers.SerializerMethodField()

    class Meta:
        model = Company
        fields = '__all__'

    def get_companylogourl(self, obj):
        return build_company_logo_url(obj, self.context.get('request'))

class ProductSerializer(serializers.ModelSerializer):
    categoryname = serializers.CharField(source='productcategoryid.productcategoryname', read_only=True)
    unitname = serializers.CharField(source='productunitid.productunitname', read_only=True)
    companyname = serializers.CharField(source='companyid.companyname', read_only=True)
    productphotourl = serializers.SerializerMethodField()
    productphotopath = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    class Meta:
        model = Products
        fields = '__all__'

    def get_productphotourl(self, obj):
        request = self.context.get('request')
        if obj.productphotopath:
            from django.conf import settings
            paths = str(obj.productphotopath).split(',')
            urls = []
            for path in paths:
                path = path.strip()
                if not path: continue
                if path.startswith('products/'):
                    path = path.replace('products/', '', 1)
                urls.append(request.build_absolute_uri(f"{settings.MEDIA_URL}{path}"))
            return urls
        return []


class CommitmentSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source='commitment_id', read_only=True)

    class Meta:
        model = Commitment
        fields = [
            'id',
            'commitment_id',
            'bill_no',
            'bill_id',
            'company_id',
            'supplier_id',
            'previous_due_date',
            'new_due_date',
            'extension_days',
            'narration',
            'created_at',
            'updated_at',
        ]
