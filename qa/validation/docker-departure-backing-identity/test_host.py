"""Use the project ledger on Windows; execute each bounded Linux case once, as non-root."""
import subprocess,sys,unittest
from pathlib import Path
class Host(unittest.TestCase):
    def case(self,name):
        args=['wsl.exe','-d','Ubuntu-22.04','-u','miracle','--exec','/usr/bin/python3','-IB','-X','utf8','qa/validation/docker-departure-backing-identity/scene.py','Backing.'+name]
        r=subprocess.run(args,capture_output=True,timeout=20);self.assertEqual(r.returncode,0,r.stderr.decode('utf8','replace')[-1800:])
    def test_five_originals_and_protected_match_history_and_fence_chain(self):self.case('test_five_originals_and_protected_match_history_and_fence_chain')
    def test_same_name_directory_replacement_is_not_the_pre_stop_object(self):self.case('test_same_name_directory_replacement_is_not_the_pre_stop_object')
    def test_rename_is_not_unlink_but_true_absence_can_be_read_back(self):self.case('test_rename_is_not_unlink_but_true_absence_can_be_read_back')
    def test_protected_replacement_and_nested_protected_sources_refused(self):self.case('test_protected_replacement_and_nested_protected_sources_refused')
    def test_symlink_at_intermediate_component_is_not_followed(self):self.case('test_symlink_at_intermediate_component_is_not_followed')
    def test_manifest_and_enrolled_root_or_scope_must_match(self):self.case('test_manifest_and_enrolled_root_or_scope_must_match')
    def test_closed_or_reopened_sample_cannot_continue_original_observation(self):self.case('test_closed_or_reopened_sample_cannot_continue_original_observation')
    def test_original_root_path_drift_cannot_prove_absence(self):self.case('test_original_root_path_drift_cannot_prove_absence')
    def test_failed_capture_and_completed_capture_release_all_descriptors(self):self.case('test_failed_capture_and_completed_capture_release_all_descriptors')
    def test_detected_replacement_permanently_invalidates_the_sample(self):self.case('test_detected_replacement_permanently_invalidates_the_sample')
    def test_cleanup_claim_keeps_uncertain_volume_if_ack_only_moved_data(self):self.case('test_cleanup_claim_keeps_uncertain_volume_if_ack_only_moved_data')
    def test_cleanup_receipt_requires_actual_absence_of_all_five_scratch_backings(self):self.case('test_cleanup_receipt_requires_actual_absence_of_all_five_scratch_backings')
if __name__=='__main__':unittest.main()
