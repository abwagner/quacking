import React, { createContext, useState, useContext, useEffect, useCallback } from 'react';
import axios from 'axios';
import { useNavigate } from 'react-router-dom';
import { useSnackbar } from 'notistack';

const AuthContext = createContext();

// Configure axios defaults
axios.defaults.baseURL = process.env.REACT_APP_API_URL || 'http://localhost:3000/api';
axios.defaults.withCredentials = true;

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();
  const { enqueueSnackbar } = useSnackbar();

  // Check if user is logged in on mount
  useEffect(() => {
    checkAuth();
  }, []);

  const checkAuth = async () => {
    try {
      const response = await axios.get('/auth/me');
      setUser(response.data.user);
    } catch (error) {
      setUser(null);
    } finally {
      setLoading(false);
    }
  };

  const login = async (email, password) => {
    try {
      const response = await axios.post('/auth/login', { email, password });
      setUser(response.data.user);
      enqueueSnackbar('Login successful!', { variant: 'success' });
      navigate('/dashboard');
      return { success: true };
    } catch (error) {
      const message = error.response?.data?.error || 'Login failed';
      enqueueSnackbar(message, { variant: 'error' });
      return { success: false, error: message };
    }
  };

  const register = async (userData) => {
    try {
      const response = await axios.post('/auth/register', userData);
      setUser(response.data.user);
      enqueueSnackbar('Registration successful!', { variant: 'success' });
      navigate('/dashboard');
      return { success: true };
    } catch (error) {
      const message = error.response?.data?.error || 'Registration failed';
      enqueueSnackbar(message, { variant: 'error' });
      return { success: false, error: message };
    }
  };

  const logout = useCallback(async () => {
    try {
      await axios.post('/auth/logout');
      setUser(null);
      navigate('/login');
      enqueueSnackbar('Logged out successfully', { variant: 'info' });
    } catch (error) {
      console.error('Logout error:', error);
      // Even if logout fails on server, clear local state
      setUser(null);
      navigate('/login');
    }
  }, [navigate, enqueueSnackbar]);

  const forgotPassword = async (email) => {
    try {
      await axios.post('/auth/forgot-password', { email });
      enqueueSnackbar('Password reset email sent!', { variant: 'success' });
      return { success: true };
    } catch (error) {
      const message = error.response?.data?.error || 'Failed to send reset email';
      enqueueSnackbar(message, { variant: 'error' });
      return { success: false, error: message };
    }
  };

  const resetPassword = async (token, password) => {
    try {
      await axios.post('/auth/reset-password', { token, password });
      enqueueSnackbar('Password reset successful!', { variant: 'success' });
      navigate('/login');
      return { success: true };
    } catch (error) {
      const message = error.response?.data?.error || 'Failed to reset password';
      enqueueSnackbar(message, { variant: 'error' });
      return { success: false, error: message };
    }
  };

  const updateProfile = async (userData) => {
    try {
      const response = await axios.put('/auth/profile', userData);
      setUser(response.data.user);
      enqueueSnackbar('Profile updated successfully!', { variant: 'success' });
      return { success: true };
    } catch (error) {
      const message = error.response?.data?.error || 'Failed to update profile';
      enqueueSnackbar(message, { variant: 'error' });
      return { success: false, error: message };
    }
  };

  // Add axios interceptor to handle 401 responses
  useEffect(() => {
    const interceptor = axios.interceptors.response.use(
      (response) => response,
      (error) => {
        if (error.response?.status === 401 && user) {
          // Token expired or invalid
          setUser(null);
          navigate('/login');
          enqueueSnackbar('Session expired. Please login again.', { variant: 'warning' });
        }
        return Promise.reject(error);
      }
    );

    return () => {
      axios.interceptors.response.eject(interceptor);
    };
  }, [user, navigate, enqueueSnackbar]);

  const value = {
    user,
    loading,
    login,
    register,
    logout,
    forgotPassword,
    resetPassword,
    updateProfile,
    checkAuth
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};
