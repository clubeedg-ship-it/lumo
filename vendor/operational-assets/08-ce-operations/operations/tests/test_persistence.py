"""Test suite for persistence layer."""
import pytest
import tempfile
import os
from pathlib import Path
from decimal import Decimal


def test_save_and_load_project(tmp_path):
    """RED: Should save project to JSON and load it back."""
    from cuttingedge.models import Project
    from cuttingedge.persistence import save_project, load_project
    
    project = Project(
        slug="test-cafe",
        name="Test Cafe Fitout",
        status="LEAD",
        currency="EUR",
        description="Full interior fitout"
    )
    
    store_dir = tmp_path / "store"
    save_project(project, store_dir)
    
    loaded = load_project("test-cafe", store_dir)
    assert loaded.slug == "test-cafe"
    assert loaded.name == "Test Cafe Fitout"
    assert loaded.status == "LEAD"
    assert loaded.description == "Full interior fitout"


def test_save_prevents_path_traversal(tmp_path):
    """RED: Should reject slugs with path traversal attempts."""
    from cuttingedge.models import Project
    from cuttingedge.persistence import save_project
    
    # This should fail at Project creation due to slug validation
    with pytest.raises(ValueError):
        Project(
            slug="../evil",
            name="Evil",
            status="LEAD",
            currency="EUR"
        )


def test_load_nonexistent_project_returns_none(tmp_path):
    """RED: Should return None for nonexistent project."""
    from cuttingedge.persistence import load_project
    
    result = load_project("nonexistent", tmp_path)
    assert result is None


def test_save_and_load_work_package(tmp_path):
    """RED: Should save and load work package."""
    from cuttingedge.models import WorkPackage
    from cuttingedge.persistence import save_package, load_package
    
    package = WorkPackage(
        package_id="pkg_001",
        project_slug="test-cafe",
        name="Counter Installation",
        scope="Install service counter",
        status="INTENDED",
        inclusions=["Materials", "Labor"],
        exclusions=["Electrical work"]
    )
    
    store_dir = tmp_path / "store"
    save_package(package, store_dir)
    
    loaded = load_package("test-cafe", "pkg_001", store_dir)
    assert loaded.package_id == "pkg_001"
    assert loaded.project_slug == "test-cafe"
    assert loaded.name == "Counter Installation"
    assert "Materials" in loaded.inclusions
    assert "Electrical work" in loaded.exclusions


def test_list_project_packages(tmp_path):
    """RED: Should list all packages for a project."""
    from cuttingedge.models import WorkPackage
    from cuttingedge.persistence import save_package, list_packages
    
    pkg1 = WorkPackage(
        package_id="pkg_001", project_slug="test-cafe",
        name="Counter", scope="Counter work", status="INTENDED"
    )
    pkg2 = WorkPackage(
        package_id="pkg_002", project_slug="test-cafe",
        name="Flooring", scope="Floor work", status="DRAWN"
    )
    
    store_dir = tmp_path / "store"
    save_package(pkg1, store_dir)
    save_package(pkg2, store_dir)
    
    packages = list_packages("test-cafe", store_dir)
    assert len(packages) == 2
    assert any(p.package_id == "pkg_001" for p in packages)
    assert any(p.package_id == "pkg_002" for p in packages)


def test_save_rejects_negative_amounts(tmp_path):
    """RED: Should reject cost lines with negative amounts."""
    from cuttingedge.models import CostLine
    from cuttingedge.persistence import save_cost_line
    
    cost_line = CostLine(
        line_id="cost_001",
        package_id="pkg_001",
        description="Invalid",
        quantity=Decimal("-5.0"),  # Negative!
        unit="m",
        rate=Decimal("10.0"),
        line_type="MATERIAL"
    )
    
    store_dir = tmp_path / "store"
    with pytest.raises(ValueError, match="negative"):
        save_cost_line(cost_line, store_dir)


def test_save_rejects_infinite_amounts(tmp_path):
    """RED: Should reject infinite/NaN amounts."""
    from cuttingedge.models import CostLine
    from cuttingedge.persistence import save_cost_line
    
    cost_line = CostLine(
        line_id="cost_001",
        package_id="pkg_001",
        description="Invalid",
        quantity=Decimal("5.0"),
        unit="m",
        rate=Decimal("Infinity"),
        line_type="MATERIAL"
    )
    
    store_dir = tmp_path / "store"
    with pytest.raises(ValueError, match="finite"):
        save_cost_line(cost_line, store_dir)


def test_audit_trail_on_save(tmp_path):
    """RED: Should record audit trail when saving."""
    from cuttingedge.models import Project
    from cuttingedge.persistence import save_project, get_audit_trail
    
    project = Project(
        slug="test-cafe",
        name="Test Cafe",
        status="LEAD",
        currency="EUR"
    )
    
    store_dir = tmp_path / "store"
    save_project(project, store_dir, actor="agent", source="test")
    
    audit = get_audit_trail("project", "test-cafe", store_dir)
    assert len(audit) >= 1
    assert audit[0]["action"] == "create"
    assert audit[0]["actor"] == "agent"
    assert audit[0]["source"] == "test"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
