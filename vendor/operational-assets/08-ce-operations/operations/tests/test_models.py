"""Test suite for CuttingEdge operational framework core entities."""
import pytest
from datetime import datetime
from decimal import Decimal


def test_project_creation_with_required_fields():
    """RED: Project entity should be created with required fields."""
    from cuttingedge.models import Project
    
    project = Project(
        slug="test-cafe",
        name="Test Cafe Fitout",
        status="LEAD",
        currency="EUR"
    )
    
    assert project.slug == "test-cafe"
    assert project.name == "Test Cafe Fitout"
    assert project.status == "LEAD"
    assert project.currency == "EUR"


def test_project_rejects_invalid_slug():
    """RED: Project should reject invalid slug characters."""
    from cuttingedge.models import Project
    
    with pytest.raises(ValueError, match="slug"):
        Project(
            slug="Test Cafe!",  # Invalid: uppercase and special chars
            name="Test Cafe",
            status="LEAD",
            currency="EUR"
        )


def test_project_rejects_invalid_status():
    """RED: Project should reject unknown status values."""
    from cuttingedge.models import Project
    
    with pytest.raises(ValueError, match="status"):
        Project(
            slug="test-cafe",
            name="Test Cafe",
            status="INVALID_STATUS",
            currency="EUR"
        )


def test_work_package_creation():
    """RED: WorkPackage should be created with scope and project link."""
    from cuttingedge.models import WorkPackage
    
    package = WorkPackage(
        package_id="pkg_001",
        project_slug="test-cafe",
        name="Counter Installation",
        scope="Install service counter with shelving",
        status="INTENDED"
    )
    
    assert package.package_id == "pkg_001"
    assert package.project_slug == "test-cafe"
    assert package.name == "Counter Installation"
    assert package.scope == "Install service counter with shelving"
    assert package.status == "INTENDED"


def test_provider_creation():
    """RED: Provider should be created with role and contact."""
    from cuttingedge.models import Provider
    
    provider = Provider(
        provider_id="prov_001",
        name="Keith Carpentry",
        roles=["carpenter", "installer"],
        contact="keith@example.com"
    )
    
    assert provider.provider_id == "prov_001"
    assert provider.name == "Keith Carpentry"
    assert "carpenter" in provider.roles
    assert provider.contact == "keith@example.com"


def test_cost_line_with_quantity_and_rate():
    """RED: CostLine should calculate total from quantity and rate."""
    from cuttingedge.models import CostLine
    
    cost_line = CostLine(
        line_id="cost_001",
        package_id="pkg_001",
        description="Oak timber for counter",
        quantity=Decimal("12.5"),
        unit="m",
        rate=Decimal("45.00"),
        line_type="MATERIAL"
    )
    
    assert cost_line.total == Decimal("562.50")
    assert cost_line.line_type == "MATERIAL"


def test_cost_line_with_fixed_price():
    """RED: CostLine should support fixed price without quantity."""
    from cuttingedge.models import CostLine
    
    cost_line = CostLine(
        line_id="cost_002",
        package_id="pkg_001",
        description="Design fee",
        quantity=None,
        unit=None,
        rate=None,
        fixed_price=Decimal("1500.00"),
        line_type="SERVICE"
    )
    
    assert cost_line.total == Decimal("1500.00")
    assert cost_line.line_type == "SERVICE"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
