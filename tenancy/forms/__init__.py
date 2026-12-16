"""Form lintas domain untuk view tenant dan platform."""

from .base import (
    BaseProductionSetupVarietyFormSet,
    CustomerForm,
    FeatureForm,
    MaterialForm,
    MemberCreateForm,
    PlanForm,
    ProductionSetupForm,
    ProductionSetupVarietyFormSet,
    RegistrationForm,
    SeedProductionSettingsForm,
    StockMovementForm,
    TenantForm,
    TenantLoginForm,
    TenantPasswordChangeForm,
    TenantPasswordResetForm,
    TenantPurgeForm,
    TenantReviewForm,
    TenantSetPasswordForm,
    VarietyForm,
)
from .production.overhead import ProductionOverheadItemForm
from .production import (
    EnergyTypeForm, EnergyTypeRateForm, MachineCostCalculatorForm, MachineEnergyRateForm,
    ProductionMachineCategoryForm, ProductionMachineForm,
)
from .inventory import (
    MAX_PURCHASE_LINES, MaterialPurchaseForm, MaterialPurchaseLineForm,
    MaterialPurchasePaymentForm,
)
from .portal import (
    PortalAccessRequestForm, PortalLoginForm, PortalPurchaseForm,
    PortalRegistrationForm, kg_field_name,
)
