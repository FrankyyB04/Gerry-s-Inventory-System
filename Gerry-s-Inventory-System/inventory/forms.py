from decimal import Decimal
from django import forms
from .models import Ingredient


class IngredientForm(forms.ModelForm):
    class Meta:
        model = Ingredient
        fields = ['item_code', 'name', 'department', 'unit', 'stock_on_hand', 'minimum_par', 'average_price']
        widgets = {
            'item_code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., LUC-MT-06'}),
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ingredient or supply name'}),
            'department': forms.Select(attrs={'class': 'form-control'}),
            'unit': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., kg, pcs, tin, sack'}),
            'stock_on_hand': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0'}),
            'minimum_par': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0'}),
            'average_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
        }

    def clean_item_code(self):
        return self.cleaned_data['item_code'].strip().upper()

    def clean_name(self):
        return self.cleaned_data['name'].strip()

    def clean_unit(self):
        return self.cleaned_data['unit'].strip().lower()

    def clean_stock_on_hand(self):
        val = self.cleaned_data['stock_on_hand']
        if val < Decimal('0'):
            raise forms.ValidationError('Stock on hand cannot be negative.')
        return val

    def clean_minimum_par(self):
        val = self.cleaned_data['minimum_par']
        if val < Decimal('0'):
            raise forms.ValidationError('Minimum par level cannot be negative.')
        return val

    def clean_average_price(self):
        val = self.cleaned_data['average_price']
        if val < Decimal('0'):
            raise forms.ValidationError('Average price cannot be negative.')
        return val
