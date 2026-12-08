from django import forms


class RucAccessForm(forms.Form):
    ruc = forms.CharField(
        label="RUC",
        max_length=11,
        min_length=11,
        widget=forms.TextInput(attrs={
            "class": "form-control form-control-lg",
            "placeholder": "Ingrese su RUC",
            "inputmode": "numeric",
            "pattern": "[0-9]{11}",
            "autocomplete": "off",
            "autofocus": True,
        }),
    )

    def clean_ruc(self):
        ruc = "".join(character for character in self.cleaned_data["ruc"] if character.isdigit())
        if len(ruc) != 11:
            raise forms.ValidationError("Ingrese un RUC válido de 11 dígitos.")
        return ruc


class ConcessionaireForm(forms.Form):
    ruc = forms.CharField(max_length=11, min_length=11)
    business_name = forms.CharField(max_length=180)

    def clean_ruc(self):
        ruc = "".join(character for character in self.cleaned_data["ruc"] if character.isdigit())
        if len(ruc) != 11:
            raise forms.ValidationError("El RUC debe tener 11 dígitos.")
        return ruc

    def clean_business_name(self):
        return " ".join(self.cleaned_data["business_name"].upper().split())
