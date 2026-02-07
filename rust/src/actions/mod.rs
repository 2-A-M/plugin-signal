//! Signal plugin actions.

pub mod send_message;
pub mod send_reaction;
pub mod list_contacts;
pub mod list_groups;

pub use send_message::{SendMessageParams, SendMessageResult, execute_send_message};
pub use send_reaction::{SendReactionParams, SendReactionResult, execute_send_reaction};
pub use list_contacts::{ListContactsParams, ContactInfo, ListContactsResult, execute_list_contacts, format_contacts_text};
pub use list_groups::{ListGroupsParams, GroupInfo, ListGroupsResult, execute_list_groups, format_groups_text};
